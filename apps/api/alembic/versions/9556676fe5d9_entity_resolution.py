"""entity resolution

Revision ID: 9556676fe5d9
Revises: d62178e23203
Create Date: 2026-11-27 02:57:17.294019

"""
from typing import Sequence, Union

import re

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9556676fe5d9'
down_revision: Union[str, None] = 'd62178e23203'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Frozen copies of the key functions as they were when this migration was
# written, so the backfill does not change if application code later does.
_STREET = {
    "street": "st", "road": "rd", "avenue": "ave", "drive": "dr", "boulevard": "blvd",
    "lane": "ln", "court": "crt", "highway": "hwy", "place": "pl", "terrace": "terr",
    "crescent": "cres", "parkway": "pkwy", "square": "sq", "north": "n", "south": "s",
    "east": "e", "west": "w",
}
_TAIL = {"ns", "nova", "scotia", "canada"}
_LEGAL = {"ltd", "limited", "inc", "incorporated", "corp", "corporation", "co", "company",
          "llc", "ulc", "lp", "the"}


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _address_key(address):
    tokens = _norm(address).split()
    while tokens and tokens[-1] in _TAIL:
        tokens.pop()
    return " ".join(_STREET.get(t, t) for t in tokens)


def _name_key(name):
    tokens = _norm((name or "").replace("&", " and ")).split()
    return " ".join([t for t in tokens if t not in _LEGAL] or tokens)


def upgrade() -> None:
    # Trigram matching for near-duplicate company names. pg_trgm is a
    # "trusted" extension: the database owner can create it.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table('entity_aliases',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('entity_type', sa.String(length=32), nullable=False),
    sa.Column('alias_key', sa.String(length=500), nullable=False),
    sa.Column('entity_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('organization_id', 'entity_type', 'alias_key', name='uq_entity_alias')
    )
    op.create_index(op.f('ix_entity_aliases_entity_id'), 'entity_aliases', ['entity_id'], unique=False)
    op.create_table('duplicate_candidates',
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('entity_type', sa.String(length=32), nullable=False),
    sa.Column('entity_a_id', sa.UUID(), nullable=False),
    sa.Column('entity_b_id', sa.UUID(), nullable=False),
    sa.Column('score', sa.Numeric(precision=4, scale=3), nullable=False),
    sa.Column('reason', sa.String(length=255), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('resolved_by_user_id', sa.UUID(), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['resolved_by_user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('entity_type', 'entity_a_id', 'entity_b_id', name='uq_duplicate_pair')
    )
    op.create_index('ix_duplicates_org_status', 'duplicate_candidates', ['organization_id', 'status'], unique=False)
    op.add_column('companies', sa.Column('name_key', sa.String(length=500), server_default='', nullable=False))
    conn = op.get_bind()
    for cid, legal_name in conn.execute(sa.text("SELECT id, legal_name FROM companies")).all():
        conn.execute(
            sa.text("UPDATE companies SET name_key = :k WHERE id = :i"),
            {"k": _name_key(legal_name), "i": cid},
        )
    for did, name, address in conn.execute(
        sa.text("SELECT id, name, address FROM developments")
    ).all():
        conn.execute(
            sa.text("UPDATE developments SET dedupe_key = :k WHERE id = :i"),
            {"k": _address_key(address) or _norm(name), "i": did},
        )
    op.create_index('ix_companies_name_key_trgm', 'companies', ['name_key'], unique=False, postgresql_using='gin', postgresql_ops={'name_key': 'gin_trgm_ops'})
    op.create_index('ix_companies_org_name_key', 'companies', ['organization_id', 'name_key'], unique=False)
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index('ix_companies_org_name_key', table_name='companies')
    op.drop_index('ix_companies_name_key_trgm', table_name='companies', postgresql_using='gin', postgresql_ops={'name_key': 'gin_trgm_ops'})
    op.drop_column('companies', 'name_key')
    op.drop_index('ix_duplicates_org_status', table_name='duplicate_candidates')
    op.drop_table('duplicate_candidates')
    op.drop_index(op.f('ix_entity_aliases_entity_id'), table_name='entity_aliases')
    op.drop_table('entity_aliases')
    # ### end Alembic commands ###
