"""ss monitor

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-30 09:10:45.840817
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('ss_ads',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('section', sa.String(length=300), nullable=False),
    sa.Column('url', sa.String(length=500), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('price', sa.Integer(), nullable=True),
    sa.Column('price_note', sa.String(length=10), nullable=False),
    sa.Column('year', sa.Integer(), nullable=True),
    sa.Column('mileage', sa.Integer(), nullable=True),
    sa.Column('memory', sa.Integer(), nullable=True),
    sa.Column('engine', sa.String(length=40), nullable=False),
    sa.Column('fuel', sa.String(length=10), nullable=False),
    sa.Column('gearbox', sa.String(length=10), nullable=False),
    sa.Column('condition', sa.String(length=100), nullable=False),
    sa.Column('city', sa.String(length=100), nullable=False),
    sa.Column('images', sa.JSON(), nullable=False),
    sa.Column('options', sa.JSON(), nullable=False),
    sa.Column('ai', sa.JSON(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('detailed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ss_ads_active'), 'ss_ads', ['active'], unique=False)
    op.create_index(op.f('ix_ss_ads_first_seen_at'), 'ss_ads', ['first_seen_at'], unique=False)
    op.create_index(op.f('ix_ss_ads_section'), 'ss_ads', ['section'], unique=False)
    op.create_table('ss_sections',
    sa.Column('path', sa.String(length=300), nullable=False),
    sa.Column('polls', sa.Integer(), nullable=False),
    sa.Column('pages', sa.Integer(), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('empty_streak', sa.Integer(), nullable=False),
    sa.Column('errors', sa.Integer(), nullable=False),
    sa.Column('error', sa.Text(), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('next_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('path')
    )
    op.create_index(op.f('ix_ss_sections_next_at'), 'ss_sections', ['next_at'], unique=False)
    op.create_table('ss_prices',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('ad_id', sa.String(length=20), nullable=False),
    sa.Column('price', sa.Integer(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['ad_id'], ['ss_ads.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ss_prices_ad_id'), 'ss_prices', ['ad_id'], unique=False)
    op.create_table('ss_searches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('sections', sa.JSON(), nullable=False),
    sa.Column('filters', sa.JSON(), nullable=False),
    sa.Column('mode', sa.String(length=10), nullable=False),
    sa.Column('notify_drop', sa.Boolean(), nullable=False),
    sa.Column('urgent_below', sa.Integer(), nullable=True),
    sa.Column('paused', sa.Boolean(), nullable=False),
    sa.Column('baseline', sa.JSON(), nullable=False),
    sa.Column('announce', sa.Boolean(), nullable=False),
    sa.Column('digest_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ss_searches_user_id'), 'ss_searches', ['user_id'], unique=False)
    op.create_table('ss_hits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('search_id', sa.Integer(), nullable=False),
    sa.Column('ad_id', sa.String(length=20), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('price', sa.Integer(), nullable=True),
    sa.Column('old_price', sa.Integer(), nullable=True),
    sa.Column('cheap', sa.Boolean(), nullable=False),
    sa.Column('favorite', sa.Boolean(), nullable=False),
    sa.Column('hidden', sa.Boolean(), nullable=False),
    sa.Column('seen', sa.Boolean(), nullable=False),
    sa.Column('stage', sa.String(length=10), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('checklist', sa.JSON(), nullable=False),
    sa.Column('costs', sa.JSON(), nullable=False),
    sa.Column('remind_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['ad_id'], ['ss_ads.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['search_id'], ['ss_searches.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('search_id', 'ad_id', name='uq_ss_hits_pair')
    )
    op.create_index(op.f('ix_ss_hits_ad_id'), 'ss_hits', ['ad_id'], unique=False)
    op.create_index(op.f('ix_ss_hits_created_at'), 'ss_hits', ['created_at'], unique=False)
    op.create_index(op.f('ix_ss_hits_remind_at'), 'ss_hits', ['remind_at'], unique=False)
    op.create_index(op.f('ix_ss_hits_search_id'), 'ss_hits', ['search_id'], unique=False)
    op.create_index(op.f('ix_ss_hits_status'), 'ss_hits', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_ss_hits_status'), table_name='ss_hits')
    op.drop_index(op.f('ix_ss_hits_search_id'), table_name='ss_hits')
    op.drop_index(op.f('ix_ss_hits_remind_at'), table_name='ss_hits')
    op.drop_index(op.f('ix_ss_hits_created_at'), table_name='ss_hits')
    op.drop_index(op.f('ix_ss_hits_ad_id'), table_name='ss_hits')
    op.drop_table('ss_hits')
    op.drop_index(op.f('ix_ss_searches_user_id'), table_name='ss_searches')
    op.drop_table('ss_searches')
    op.drop_index(op.f('ix_ss_prices_ad_id'), table_name='ss_prices')
    op.drop_table('ss_prices')
    op.drop_index(op.f('ix_ss_sections_next_at'), table_name='ss_sections')
    op.drop_table('ss_sections')
    op.drop_index(op.f('ix_ss_ads_section'), table_name='ss_ads')
    op.drop_index(op.f('ix_ss_ads_first_seen_at'), table_name='ss_ads')
    op.drop_index(op.f('ix_ss_ads_active'), table_name='ss_ads')
    op.drop_table('ss_ads')
