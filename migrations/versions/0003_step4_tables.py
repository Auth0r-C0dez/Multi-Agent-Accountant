"""Step 4 tables for simulation runs, client metrics, instruction versions, and file manager."""
from alembic import op
import sqlalchemy as sa

revision = "0003_step4_tables"
down_revision = "0002_execution_records"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "simulation_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("scenario", sa.String(), nullable=False),
        sa.Column("client_count", sa.Integer(), nullable=False),
        sa.Column("total_days", sa.Integer(), nullable=False),
        sa.Column("last_committed_day", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("speed", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("fault_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("status", sa.String(), nullable=False, server_default="PENDING"),
        sa.Column("checkpoint_json", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "simulation_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("simulation_id", sa.String(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_simulation_events_simulation_id", "simulation_events", ["simulation_id"])

    op.create_table(
        "client_metrics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("simulation_id", sa.String(), nullable=False),
        sa.Column("client_id", sa.String(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("valuation", sa.Numeric(20, 2), nullable=False),
        sa.Column("daily_return", sa.Float(), nullable=False),
        sa.Column("sharpe", sa.Float(), nullable=False),
        sa.Column("drawdown", sa.Float(), nullable=False),
        sa.Column("drift", sa.Float(), nullable=False),
        sa.Column("inside_bands", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_client_metrics_simulation_id", "client_metrics", ["simulation_id"])
    op.create_index("ix_client_metrics_client_id", "client_metrics", ["client_id"])

    op.create_table(
        "instruction_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agent_name", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("parameters_json", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_instruction_versions_agent_name", "instruction_versions", ["agent_name"])

    op.create_table(
        "managed_files",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("storage_path", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_managed_files_category", "managed_files", ["category"])

    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON simulation_runs, simulation_events, client_metrics, instruction_versions, managed_files TO yubi_app")
        op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO yubi_app")


def downgrade():
    op.drop_table("managed_files")
    op.drop_table("instruction_versions")
    op.drop_table("client_metrics")
    op.drop_table("simulation_events")
    op.drop_table("simulation_runs")
