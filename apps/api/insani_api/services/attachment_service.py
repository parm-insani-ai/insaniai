"""File attachments on requests for quotes and on bids.

Files are stored in a folder on this machine (UPLOAD_DIR) under a random
name. The user's filename is kept only as a label; it is never used as a
path. Type is decided from the file's first bytes, not from what the
uploader claims, and only a short list of document types is accepted.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.models import Attachment

MAX_FILES_PER_OWNER = 20
_ZIP = b"PK\x03\x04"
# extension -> (media type, required leading bytes)
ALLOWED: dict[str, tuple[str, bytes]] = {
    "pdf": ("application/pdf", b"%PDF-"),
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", _ZIP),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _ZIP),
    "dwg": ("application/acad", b"AC10"),
}


class AttachmentError(Exception):
    pass


def _root() -> Path:
    root = Path(settings.upload_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def clean_filename(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", (name or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return (base or "file")[:200]


def check(filename: str, data: bytes) -> tuple[str, str]:
    """(clean filename, media type) or AttachmentError."""
    name = clean_filename(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED:
        raise AttachmentError("Only PDF, PNG, JPG, DOCX, XLSX and DWG files are accepted")
    if not data:
        raise AttachmentError("The file is empty")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AttachmentError(f"The file is larger than {settings.max_upload_mb} MB")
    media_type, magic = ALLOWED[ext]
    if not data.startswith(magic):
        raise AttachmentError(f"The file's contents are not a real .{ext} file")
    return name, media_type


async def listing(db: AsyncSession, owner_type: str, owner_id: uuid.UUID) -> list[Attachment]:
    return list(
        (await db.execute(
            select(Attachment).where(Attachment.owner_type == owner_type, Attachment.owner_id == owner_id)
            .order_by(Attachment.created_at)
        )).scalars()
    )


async def store(
    db: AsyncSession, *, organization_id: uuid.UUID, owner_type: str, owner_id: uuid.UUID,
    filename: str, data: bytes, user_id: uuid.UUID | None = None,
) -> Attachment:
    name, media_type = check(filename, data)
    if len(await listing(db, owner_type, owner_id)) >= MAX_FILES_PER_OWNER:
        raise AttachmentError(f"No more than {MAX_FILES_PER_OWNER} files can be attached here")
    key = secrets.token_hex(24)
    (_root() / key).write_bytes(data)
    att = Attachment(
        organization_id=organization_id, owner_type=owner_type, owner_id=owner_id, filename=name,
        media_type=media_type, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key, uploaded_by_user_id=user_id,
    )
    db.add(att)
    await db.flush()
    return att


def read(att: Attachment) -> bytes:
    path = (_root() / att.storage_key).resolve()
    if _root() not in path.parents or not re.fullmatch(r"[0-9a-f]{48}", att.storage_key):
        raise AttachmentError("Invalid storage key")  # defence in depth; keys are generated here
    return path.read_bytes()


async def remove(db: AsyncSession, att: Attachment) -> None:
    (_root() / att.storage_key).unlink(missing_ok=True)
    await db.delete(att)
    await db.flush()


def describe(att: Attachment) -> dict:
    return {"id": att.id, "filename": att.filename, "size_bytes": att.size_bytes, "media_type": att.media_type}
