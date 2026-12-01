"""Stage 5: commit events, portfolio visibility flags, class deadline

Revision ID: 0004_stage5_portfolio
Revises: 0003_add_analysis_job_metrics
Create Date: 2026-12-01 12:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0004_stage5_portfolio'
down_revision: Union[str, None] = '0003_add_analysis_job_metrics'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('portfolio_public', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('is_public_portfolio', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column('classes', sa.Column('deadline', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'commit_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('repository_id', sa.Integer(), nullable=False),
        sa.Column('commit_sha', sa.String(length=40), nullable=False),
        sa.Column('committed_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['repository_id'], ['repositories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('repository_id', 'commit_sha', name='uq_commit_event_repo_sha'),
    )
    op.create_index('ix_commit_events_repository_id', 'commit_events', ['repository_id'])
    op.create_index('ix_commit_events_committed_at', 'commit_events', ['committed_at'])


def downgrade() -> None:
    op.drop_index('ix_commit_events_committed_at', table_name='commit_events')
    op.drop_index('ix_commit_events_repository_id', table_name='commit_events')
    op.drop_table('commit_events')
    op.drop_column('classes', 'deadline')
    op.drop_column('repositories', 'is_public_portfolio')
    op.drop_column('users', 'portfolio_public')
