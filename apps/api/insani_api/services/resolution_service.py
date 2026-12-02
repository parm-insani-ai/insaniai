"""Entity resolution: find records that may be the same thing, and merge them.

Exact matches (same company name key, same development key) are merged at
ingest. This module handles the uncertain cases. It only *flags* pairs;
a person decides. Merging is deterministic application code.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from itertools import combinations

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    AuditLog,
    Base,
    Company,
    Development,
    DuplicateCandidate,
    EntityAlias,
    Evidence,
)
from insani_api.services.ingest_service import address_key

# Stage 1 (database, trigram): cheap shortlist of roughly similar names.
COMPANY_NAME_SHORTLIST = 0.45
# Stage 2 (here): the *distinctive* part of the two names must nearly match.
# Without this, every "X Construction" resembles every "Y Construction".
COMPANY_NAME_SIMILARITY = 0.85
_GENERIC_NAME_WORDS = frozenset(
    """construction contracting contractors contractor builders building services service
    enterprises group holdings holding electric electrical mechanical plumbing heating roofing
    paving excavating excavation excavations landscaping landscape engineering consultants
    consulting associates architects architecture solutions systems industries industrial supply
    supplies equipment rentals trucking transport management developments property maintenance
    restoration installations fabrication welding carpentry renovations painting flooring masonry
    concrete asphalt steel glass fencing fence drilling and of sons son bros brothers""".split()
)
MAX_GROUP_FOR_ALL_PAIRS = 5
MODELS = {"development": Development, "company": Company}
# Link tables where the loser's row is simply dropped if the keeper already has it.
_DROP_ON_CONFLICT = {"company_capabilities", "development_participants"}
_NEVER_COPIED = {"id", "created_at", "updated_at", "organization_id", "dedupe_key", "name_key"}


class MergeConflict(Exception):
    pass


def _pair(a: uuid.UUID, b: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


def name_similarity(key_a: str, key_b: str) -> float:
    """How alike two company name keys are once generic trade words are set aside."""
    a = " ".join(t for t in key_a.split() if t not in _GENERIC_NAME_WORDS)
    b = " ".join(t for t in key_b.split() if t not in _GENERIC_NAME_WORDS)
    if not a or not b:  # a name made only of generic words: compare it whole
        a, b = key_a, key_b
    return SequenceMatcher(None, a, b).ratio()


def _pairs(ids: list[uuid.UUID]):
    if len(ids) <= MAX_GROUP_FOR_ALL_PAIRS:
        return combinations(ids, 2)
    return zip(ids, ids[1:])  # large cluster: chain instead of n² pairs


async def scan(db: AsyncSession, organization_id: uuid.UUID) -> int:
    """Flag new possible duplicates. Returns how many pairs were added."""
    found: dict[tuple[str, uuid.UUID, uuid.UUID], tuple[float, str]] = {}

    # Developments: same normalised address, or the same coordinates.
    devs = (
        await db.execute(
            select(Development.id, Development.address, Development.latitude, Development.longitude)
            .where(Development.organization_id == organization_id)
            .order_by(Development.created_at, Development.id)
        )
    ).all()
    by_address, by_point = defaultdict(list), defaultdict(list)
    for dev_id, address, lat, lon in devs:
        if key := address_key(address):
            by_address[key].append(dev_id)
        if lat is not None and lon is not None:
            by_point[(round(float(lat), 5), round(float(lon), 5))].append(dev_id)
    for groups, score, reason in ((by_point, 0.9, "Same map location"), (by_address, 1.0, "Same address")):
        for ids in groups.values():
            for a, b in _pairs(ids):
                found[("development", *_pair(a, b))] = (score, reason)

    # Companies: similar names (trigram), or a shared website or phone.
    rows = await db.execute(
        text(
            "SELECT a.id, b.id, a.name_key, b.name_key "
            "FROM companies a JOIN companies b "
            "  ON a.organization_id = b.organization_id AND a.id < b.id AND a.name_key % b.name_key "
            "WHERE a.organization_id = :org AND a.name_key <> '' "
            "  AND similarity(a.name_key, b.name_key) >= :threshold"
        ),
        {"org": organization_id, "threshold": COMPANY_NAME_SHORTLIST},
    )
    for a, b, key_a, key_b in rows:
        score = name_similarity(key_a, key_b)
        if score >= COMPANY_NAME_SIMILARITY:
            found[("company", *_pair(a, b))] = (round(score, 3), "Similar name")
    companies = (
        await db.execute(
            select(Company.id, Company.website, Company.public_phone)
            .where(Company.organization_id == organization_id)
            .order_by(Company.created_at, Company.id)
        )
    ).all()
    by_site, by_phone = defaultdict(list), defaultdict(list)
    for cid, website, phone in companies:
        site = (website or "").lower().removeprefix("https://").removeprefix("http://")
        if site := site.removeprefix("www.").strip("/"):
            by_site[site].append(cid)
        digits = "".join(ch for ch in (phone or "") if ch.isdigit())
        if len(digits) >= 10:
            by_phone[digits[-10:]].append(cid)
    for groups, reason in ((by_phone, "Same phone number"), (by_site, "Same website")):
        for ids in groups.values():
            for a, b in _pairs(ids):
                found.setdefault(("company", *_pair(a, b)), (0.95, reason))

    if not found:
        return 0
    existing = {
        (t, a, b)
        for t, a, b in await db.execute(
            select(
                DuplicateCandidate.entity_type,
                DuplicateCandidate.entity_a_id,
                DuplicateCandidate.entity_b_id,
            ).where(DuplicateCandidate.organization_id == organization_id)
        )
    }
    added = 0
    for (entity_type, a, b), (score, reason) in found.items():
        if (entity_type, a, b) in existing:
            continue  # includes dismissed pairs: never re-raised
        db.add(
            DuplicateCandidate(
                organization_id=organization_id,
                entity_type=entity_type,
                entity_a_id=a,
                entity_b_id=b,
                score=score,
                reason=reason,
            )
        )
        added += 1
    await db.flush()
    return added


def _fk_columns(target_table: str):
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            if any(fk.column.table.name == target_table and fk.column.name == "id" for fk in col.foreign_keys):
                yield table, col


async def merge(
    db: AsyncSession, candidate: DuplicateCandidate, keep_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Fold the other record of the pair into `keep_id` and delete it."""
    if candidate.status != "pending":
        raise MergeConflict(f"Already {candidate.status}")
    if keep_id not in (candidate.entity_a_id, candidate.entity_b_id):
        raise MergeConflict("`keep` must be one of the two records")
    lose_id = candidate.entity_b_id if keep_id == candidate.entity_a_id else candidate.entity_a_id
    model = MODELS[candidate.entity_type]
    org = candidate.organization_id
    rows = (
        await db.execute(
            select(model).where(model.id.in_([keep_id, lose_id]), model.organization_id == org)
        )
    ).scalars().all()
    by_id = {r.id: r for r in rows}
    if len(by_id) != 2:
        raise MergeConflict("One of the records no longer exists")
    keeper, loser = by_id[keep_id], by_id[lose_id]
    loser_label = getattr(loser, "legal_name", None) or getattr(loser, "name", "")

    # 1. Everything that points at the loser now points at the keeper.
    for table, col in _fk_columns(model.__tablename__):
        if table.name in _DROP_ON_CONFLICT:
            ids = (await db.execute(select(table.c.id).where(col == lose_id))).scalars().all()
            for row_id in ids:
                try:
                    async with db.begin_nested():
                        await db.execute(update(table).where(table.c.id == row_id).values({col.name: keep_id}))
                except IntegrityError:
                    await db.execute(delete(table).where(table.c.id == row_id))
        else:
            try:
                async with db.begin_nested():
                    await db.execute(update(table).where(col == lose_id).values({col.name: keep_id}))
            except IntegrityError as exc:
                raise MergeConflict(
                    f"Both records have conflicting entries in {table.name}; resolve those first"
                ) from exc

    # 2. Evidence follows the record; identical (field, source) rows are dropped.
    have = {
        (f, s)
        for f, s in await db.execute(
            select(Evidence.field_name, Evidence.source_id).where(
                Evidence.entity_type == candidate.entity_type, Evidence.entity_id == keep_id
            )
        )
    }
    for ev in (
        await db.execute(
            select(Evidence).where(
                Evidence.entity_type == candidate.entity_type, Evidence.entity_id == lose_id
            )
        )
    ).scalars():
        if (ev.field_name, ev.source_id) in have:
            await db.delete(ev)
        else:
            ev.entity_id = keep_id

    # 3. The keeper's own values win; the loser only fills blanks.
    for column in model.__table__.columns:
        if column.name in _NEVER_COPIED or column.name in ("name", "legal_name"):
            continue
        if getattr(keeper, column.name) in (None, "") and getattr(loser, column.name) not in (None, ""):
            setattr(keeper, column.name, getattr(loser, column.name))

    # 4. Remember the loser's identity so discovery does not recreate it.
    alias_key = loser.dedupe_key if candidate.entity_type == "development" else loser.name_key
    await db.execute(
        update(EntityAlias)
        .where(EntityAlias.entity_type == candidate.entity_type, EntityAlias.entity_id == lose_id)
        .values(entity_id=keep_id)
    )
    if alias_key:
        db.add(
            EntityAlias(
                organization_id=org,
                entity_type=candidate.entity_type,
                alias_key=alias_key,
                entity_id=keep_id,
            )
        )

    # 5. Close this pair, drop other pairs that involved the loser, delete it.
    now = datetime.now(timezone.utc)
    candidate.status, candidate.resolved_by_user_id, candidate.resolved_at = "merged", user_id, now
    await db.flush()
    await db.execute(
        delete(DuplicateCandidate).where(
            DuplicateCandidate.id != candidate.id,
            DuplicateCandidate.entity_type == candidate.entity_type,
            or_(DuplicateCandidate.entity_a_id == lose_id, DuplicateCandidate.entity_b_id == lose_id),
        )
    )
    await db.delete(loser)
    db.add(
        AuditLog(
            organization_id=org,
            actor_user_id=user_id,
            action=f"{candidate.entity_type}.merged",
            entity_type=candidate.entity_type,
            entity_id=keep_id,
            before_json={"merged_id": str(lose_id), "merged_name": loser_label},
            after_json={"candidate_id": str(candidate.id)},
        )
    )
    await db.flush()


async def dismiss(db: AsyncSession, candidate: DuplicateCandidate, user_id: uuid.UUID) -> None:
    if candidate.status != "pending":
        raise MergeConflict(f"Already {candidate.status}")
    candidate.status = "dismissed"
    candidate.resolved_by_user_id = user_id
    candidate.resolved_at = datetime.now(timezone.utc)
    db.add(
        AuditLog(
            organization_id=candidate.organization_id,
            actor_user_id=user_id,
            action="duplicate.dismissed",
            entity_type=candidate.entity_type,
            entity_id=candidate.entity_a_id,
            after_json={"other_id": str(candidate.entity_b_id)},
        )
    )
    await db.flush()


async def merge_exact_companies(db: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID | None) -> tuple[int, int]:
    """Merge company pairs whose distinctive names are identical. Returns (merged, skipped).

    The record with more evidence is kept. Project pairs are never merged this way.
    """
    candidates = (
        await db.execute(
            select(DuplicateCandidate)
            .where(
                DuplicateCandidate.organization_id == organization_id,
                DuplicateCandidate.entity_type == "company",
                DuplicateCandidate.status == "pending",
                DuplicateCandidate.reason == "Similar name",
                DuplicateCandidate.score >= 1,
            )
            .order_by(DuplicateCandidate.id)
            .with_for_update()
        )
    ).scalars().all()
    merged = skipped = 0
    for cand in candidates:
        current = (
            await db.execute(select(DuplicateCandidate.status).where(DuplicateCandidate.id == cand.id))
        ).scalar_one_or_none()
        if current != "pending":  # an earlier merge in this loop removed one of its records
            continue
        evidence = dict(
            (await db.execute(
                select(Evidence.entity_id, func.count())
                .where(Evidence.entity_type == "company", Evidence.entity_id.in_([cand.entity_a_id, cand.entity_b_id]))
                .group_by(Evidence.entity_id)
            )).all()
        )
        keep = max((cand.entity_a_id, cand.entity_b_id), key=lambda i: (evidence.get(i, 0), str(i)))
        try:
            async with db.begin_nested():
                await merge(db, cand, keep, user_id)
            merged += 1
        except MergeConflict:
            skipped += 1
    return merged, skipped
