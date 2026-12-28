"""Add Phase 17 branch-verified remediation persistence tables."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_branch_remediation"
down_revision = "0002_incident_investigations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_proposals",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "incident_id",
            sa.String(length=36),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), unique=True, nullable=True),
        sa.Column("proposer_identity", sa.String(length=255), nullable=False),
        sa.Column("target_repository", sa.String(length=255), nullable=False),
        sa.Column("base_branch", sa.String(length=128), nullable=False, server_default="main"),
        sa.Column("base_commit", sa.String(length=64), nullable=False),
        sa.Column("target_file_path", sa.String(length=255), nullable=False),
        sa.Column("patch_description", sa.Text(), nullable=False, server_default=""),
        sa.Column("original_content_hash", sa.String(length=64), nullable=False),
        sa.Column("proposed_content_hash", sa.String(length=64), nullable=False),
        sa.Column("proposed_content", sa.Text(), nullable=False),
        sa.Column("patch_hash", sa.String(length=64), nullable=False),
        sa.Column("unified_diff", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="PROPOSED"),
        sa.Column("risk_level", sa.String(length=16), nullable=False, server_default="MEDIUM"),
        sa.Column("rca_hypothesis_id", sa.String(length=128), nullable=True),
        sa.Column("evidence_ids_json", sa.JSON(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("errors_json", sa.JSON(), nullable=False),
        sa.Column("destructive_findings_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_remediation_proposals_incident_status",
        "remediation_proposals",
        ["incident_id", "status"],
    )
    op.create_index(
        "ix_remediation_proposals_proposer",
        "remediation_proposals",
        ["proposer_identity"],
    )
    op.create_index(
        "ix_remediation_proposals_patch_hash",
        "remediation_proposals",
        ["patch_hash"],
    )

    op.create_table(
        "verification_runs",
        sa.Column("id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "proposal_id",
            sa.String(length=36),
            sa.ForeignKey("remediation_proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("requested_by_identity", sa.String(length=255), nullable=False),
        sa.Column("parent_branch_id", sa.String(length=128), nullable=False),
        sa.Column("child_branch_id", sa.String(length=128), nullable=True),
        sa.Column("base_commit", sa.String(length=64), nullable=False),
        sa.Column("patch_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="RUNNING"),
        sa.Column("verdict", sa.String(length=32), nullable=False, server_default="FAILED"),
        sa.Column("before_metrics_json", sa.JSON(), nullable=False),
        sa.Column("after_metrics_json", sa.JSON(), nullable=False),
        sa.Column("dq_comparison_json", sa.JSON(), nullable=True),
        sa.Column("sql_dbt_results_json", sa.JSON(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=False),
        sa.Column("branch_cleaned_up", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cleanup_status", sa.String(length=32), nullable=False, server_default="NOT_CREATED"),
        sa.Column("cleanup_error", sa.Text(), nullable=True),
        sa.Column("live_mode", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "proposal_id", "idempotency_key", name="uq_verification_proposal_idempotency"
        ),
    )
    op.create_index("ix_verification_runs_proposal_id", "verification_runs", ["proposal_id"])
    op.create_index("ix_verification_runs_patch_hash", "verification_runs", ["patch_hash"])

    op.create_table(
        "approval_records",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "proposal_id",
            sa.String(length=36),
            sa.ForeignKey("remediation_proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "verification_run_id",
            sa.String(length=64),
            sa.ForeignKey("verification_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("patch_hash", sa.String(length=64), nullable=False),
        sa.Column("approver_identity", sa.String(length=255), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "proposal_id",
            "verification_run_id",
            "approver_identity",
            "decision",
            name="uq_approval_proposal_run_actor_decision",
        ),
    )
    op.create_index("ix_approval_records_proposal_id", "approval_records", ["proposal_id"])

    op.create_table(
        "github_handoffs",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "proposal_id",
            sa.String(length=36),
            sa.ForeignKey("remediation_proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "verification_run_id",
            sa.String(length=64),
            sa.ForeignKey("verification_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("approved_patch_hash", sa.String(length=64), nullable=False),
        sa.Column("repository", sa.String(length=255), nullable=False),
        sa.Column("source_branch", sa.String(length=255), nullable=False),
        sa.Column("target_branch", sa.String(length=128), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("pr_url", sa.String(length=512), nullable=True),
        sa.Column("draft", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDING"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by_identity", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("proposal_id", name="uq_github_handoff_proposal"),
        sa.UniqueConstraint("idempotency_key", name="uq_github_handoff_idempotency"),
    )

    op.create_table(
        "remediation_audit_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column(
            "proposal_id",
            sa.String(length=36),
            sa.ForeignKey("remediation_proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor_identity", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("previous_state", sa.String(length=40), nullable=True),
        sa.Column("new_state", sa.String(length=40), nullable=True),
        sa.Column("patch_hash", sa.String(length=64), nullable=True),
        sa.Column("verification_run_id", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.String(length=128), nullable=True),
        sa.Column("prev_event_sha256", sa.String(length=64), nullable=False),
        sa.Column("event_sha256", sa.String(length=64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("proposal_id", "seq", name="uq_remediation_audit_proposal_seq"),
    )
    op.create_index(
        "ix_remediation_audit_proposal_id", "remediation_audit_events", ["proposal_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_remediation_audit_proposal_id", table_name="remediation_audit_events")
    op.drop_table("remediation_audit_events")
    op.drop_table("github_handoffs")
    op.drop_index("ix_approval_records_proposal_id", table_name="approval_records")
    op.drop_table("approval_records")
    op.drop_index("ix_verification_runs_patch_hash", table_name="verification_runs")
    op.drop_index("ix_verification_runs_proposal_id", table_name="verification_runs")
    op.drop_table("verification_runs")
    op.drop_index("ix_remediation_proposals_patch_hash", table_name="remediation_proposals")
    op.drop_index("ix_remediation_proposals_proposer", table_name="remediation_proposals")
    op.drop_index(
        "ix_remediation_proposals_incident_status", table_name="remediation_proposals"
    )
    op.drop_table("remediation_proposals")
