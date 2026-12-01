"""Add metrics JSON column to analysis_jobs

Revision ID: 0003_add_analysis_job_metrics
Revises: 0002_add_repo_settings
Create Date: 2026-11-29 19:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003_add_analysis_job_metrics'
down_revision: Union[str, None] = '0002_add_repo_settings'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('analysis_jobs', sa.Column('metrics', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('analysis_jobs', 'metrics')
