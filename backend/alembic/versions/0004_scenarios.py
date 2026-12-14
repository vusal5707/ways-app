"""scenarios

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-14 04:14:51.875194
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('scenarios',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('template', sa.String(length=40), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('trigger', sa.JSON(), nullable=False),
    sa.Column('steps', sa.JSON(), nullable=False),
    sa.Column('limits', sa.JSON(), nullable=False),
    sa.Column('state', sa.JSON(), nullable=False),
    sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_scenarios_next_run_at'), 'scenarios', ['next_run_at'], unique=False)
    op.create_index(op.f('ix_scenarios_user_id'), 'scenarios', ['user_id'], unique=False)
    op.create_table('scenario_runs',
    sa.Column('id', sa.String(length=32), nullable=False),
    sa.Column('scenario_id', sa.String(length=32), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('source', sa.String(length=40), nullable=False),
    sa.Column('trigger_data', sa.JSON(), nullable=False),
    sa.Column('vars', sa.JSON(), nullable=False),
    sa.Column('step_index', sa.Integer(), nullable=False),
    sa.Column('log', sa.JSON(), nullable=False),
    sa.Column('error', sa.Text(), nullable=False),
    sa.Column('cost', sa.Numeric(precision=10, scale=4), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['scenario_id'], ['scenarios.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_scenario_runs_created_at'), 'scenario_runs', ['created_at'], unique=False)
    op.create_index(op.f('ix_scenario_runs_scenario_id'), 'scenario_runs', ['scenario_id'], unique=False)
    op.create_index(op.f('ix_scenario_runs_status'), 'scenario_runs', ['status'], unique=False)
    op.create_index(op.f('ix_scenario_runs_user_id'), 'scenario_runs', ['user_id'], unique=False)
    op.add_column('generations', sa.Column('run_id', sa.String(length=32), nullable=True))
    op.create_index(op.f('ix_generations_run_id'), 'generations', ['run_id'], unique=False)
    op.add_column('jobs', sa.Column('run_id', sa.String(length=32), nullable=True))
    op.create_index(op.f('ix_jobs_run_id'), 'jobs', ['run_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_jobs_run_id'), table_name='jobs')
    op.drop_column('jobs', 'run_id')
    op.drop_index(op.f('ix_generations_run_id'), table_name='generations')
    op.drop_column('generations', 'run_id')
    op.drop_index(op.f('ix_scenario_runs_user_id'), table_name='scenario_runs')
    op.drop_index(op.f('ix_scenario_runs_status'), table_name='scenario_runs')
    op.drop_index(op.f('ix_scenario_runs_scenario_id'), table_name='scenario_runs')
    op.drop_index(op.f('ix_scenario_runs_created_at'), table_name='scenario_runs')
    op.drop_table('scenario_runs')
    op.drop_index(op.f('ix_scenarios_user_id'), table_name='scenarios')
    op.drop_index(op.f('ix_scenarios_next_run_at'), table_name='scenarios')
    op.drop_table('scenarios')
