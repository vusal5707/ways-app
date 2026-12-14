"""jobs: нарезка, ролики из ссылки, UGC

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14 02:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'jobs',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False, server_default=''),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='queued'),
        sa.Column('stage', sa.String(length=200), nullable=False, server_default=''),
        sa.Column('progress', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('state', sa.JSON(), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('error', sa.Text(), nullable=False, server_default=''),
        sa.Column('cost', sa.Numeric(precision=10, scale=4), nullable=False, server_default='0'),
        sa.Column('cancel_requested', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_jobs_user_id', 'jobs', ['user_id'])
    op.create_index('ix_jobs_kind', 'jobs', ['kind'])
    op.create_index('ix_jobs_status', 'jobs', ['status'])
    op.create_index('ix_jobs_created_at', 'jobs', ['created_at'])
    op.add_column('generations', sa.Column('job_id', sa.String(length=32), nullable=True))
    op.create_index('ix_generations_job_id', 'generations', ['job_id'])


def downgrade() -> None:
    op.drop_index('ix_generations_job_id', table_name='generations')
    op.drop_column('generations', 'job_id')
    op.drop_table('jobs')
