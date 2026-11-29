"""Add repo check toggles, hook_id, access token and container_id

Revision ID: 0002_add_repo_settings
Revises: 0001_initial_tables
Create Date: 2026-11-29 19:15:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0002_add_repo_settings'
down_revision: Union[str, None] = '0001_initial_tables'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # User token
    op.add_column('users', sa.Column('github_access_token', sa.String(length=255), nullable=True))

    # Repository toggles and hook_id
    op.add_column('repositories', sa.Column('github_hook_id', sa.Integer(), nullable=True))
    op.add_column(
        'repositories',
        sa.Column('enabled_lint', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('enabled_tests', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('enabled_complexity', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('enabled_audit', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('enabled_secrets', sa.Boolean(), server_default='true', nullable=False),
    )
    op.add_column(
        'repositories',
        sa.Column('enabled_pr_comments', sa.Boolean(), server_default='true', nullable=False),
    )

    # AnalysisJob container_id
    op.add_column('analysis_jobs', sa.Column('container_id', sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column('analysis_jobs', 'container_id')
    op.drop_column('repositories', 'enabled_pr_comments')
    op.drop_column('repositories', 'enabled_secrets')
    op.drop_column('repositories', 'enabled_audit')
    op.drop_column('repositories', 'enabled_complexity')
    op.drop_column('repositories', 'enabled_tests')
    op.drop_column('repositories', 'enabled_lint')
    op.drop_column('repositories', 'github_hook_id')
    op.drop_column('users', 'github_access_token')
