"""Reliability and teacher decisions: attempts and append-only decisions.

Revision ID: 0002_reliability_and_decisions
Revises: 0001_initial
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_reliability_and_decisions"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysis_attempts",
        sa.Column("attempt_id", sa.String(64), primary_key=True),
        sa.Column(
            "job_id",
            sa.String(64),
            sa.ForeignKey("analysis_jobs.job_id"),
            nullable=False,
        ),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("analyzer_id", sa.String(64), nullable=False),
        sa.Column("analyzer_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("diagnostics", sa.JSON(), nullable=True),
        sa.UniqueConstraint(
            "job_id", "attempt_no", name="uq_attempt_job_attempt_no"
        ),
    )
    op.create_index("ix_analysis_attempts_job_id", "analysis_attempts", ["job_id"])

    op.create_table(
        "teacher_decisions",
        sa.Column("decision_id", sa.String(64), primary_key=True),
        sa.Column(
            "report_id",
            sa.String(64),
            sa.ForeignKey("analysis_reports.report_id"),
            nullable=False,
        ),
        sa.Column("teacher_id", sa.String(128), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_teacher_decisions_report_id", "teacher_decisions", ["report_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_teacher_decisions_report_id", table_name="teacher_decisions")
    op.drop_table("teacher_decisions")
    op.drop_index("ix_analysis_attempts_job_id", table_name="analysis_attempts")
    op.drop_table("analysis_attempts")
