"""Add incident_investigations table for Official Phase 16."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_incident_investigations"
down_revision = "0001_initial_incidents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "incident_investigations",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "incident_id",
            sa.String(length=36),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(length=128), unique=True, nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column(
            "analysis_id",
            sa.String(length=36),
            sa.ForeignKey("incident_analyses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("leading_candidate_id", sa.String(length=128), nullable=True),
        sa.Column("narrative", sa.Text(), nullable=False, server_default=""),
        sa.Column("cited_evidence_ids", sa.JSON(), nullable=False),
        sa.Column("invalid_citations", sa.JSON(), nullable=False),
        sa.Column("unresolved_questions", sa.JSON(), nullable=False),
        sa.Column("tool_calls", sa.JSON(), nullable=False),
        sa.Column("iteration_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_backend", sa.String(length=32), nullable=False, server_default="memory"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_incident_investigations_incident_id", "incident_investigations", ["incident_id"])
    op.create_index("ix_incident_investigations_thread_id", "incident_investigations", ["thread_id"])


def downgrade() -> None:
    op.drop_index("ix_incident_investigations_thread_id", table_name="incident_investigations")
    op.drop_index("ix_incident_investigations_incident_id", table_name="incident_investigations")
    op.drop_table("incident_investigations")
