"""trends

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16 02:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('trend_items',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('region', sa.String(length=8), nullable=False),
    sa.Column('key', sa.String(length=300), nullable=False),
    sa.Column('title', sa.String(length=500), nullable=False),
    sa.Column('url', sa.String(length=1000), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('metric', sa.BigInteger(), nullable=True),
    sa.Column('rank', sa.Integer(), nullable=False),
    sa.Column('extra', sa.JSON(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('source', 'kind', 'region', 'key', name='uq_trend_items_key')
    )
    op.create_index(op.f('ix_trend_items_source'), 'trend_items', ['source'], unique=False)
    op.create_index(op.f('ix_trend_items_active'), 'trend_items', ['active'], unique=False)
    op.create_index(op.f('ix_trend_items_first_seen_at'), 'trend_items', ['first_seen_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_trend_items_first_seen_at'), table_name='trend_items')
    op.drop_index(op.f('ix_trend_items_active'), table_name='trend_items')
    op.drop_index(op.f('ix_trend_items_source'), table_name='trend_items')
    op.drop_table('trend_items')
