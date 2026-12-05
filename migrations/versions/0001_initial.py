"""Initial schema."""
from alembic import op
import sqlalchemy as sa

revision="0001_initial"
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("clients", sa.Column("id", sa.String(), primary_key=True))
    op.create_table("portfolios", sa.Column("id", sa.String(), primary_key=True), sa.Column("client_id", sa.String(), sa.ForeignKey("clients.id"), nullable=False, unique=True), sa.Column("cash", sa.Numeric(20,2), nullable=False), sa.Column("version", sa.Integer(), nullable=False), sa.CheckConstraint("cash >= 0", name="ck_portfolio_cash_nonnegative"))
    op.create_index("ix_portfolios_client_id", "portfolios", ["client_id"])
    op.create_table("holdings", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("portfolio_id", sa.String(), sa.ForeignKey("portfolios.id"), nullable=False), sa.Column("asset_id", sa.String(), nullable=False), sa.Column("quantity", sa.Numeric(24,8), nullable=False), sa.Column("version", sa.Integer(), nullable=False), sa.UniqueConstraint("portfolio_id","asset_id"), sa.CheckConstraint("quantity >= 0", name="ck_holding_quantity_nonnegative"))
    op.create_index("ix_holdings_portfolio_id", "holdings", ["portfolio_id"])
    op.create_index("ix_holdings_asset_id", "holdings", ["asset_id"])
    op.create_table("orders", sa.Column("id", sa.String(), primary_key=True), sa.Column("client_id", sa.String(), sa.ForeignKey("clients.id"), nullable=False), sa.Column("idempotency_key", sa.String(), nullable=False), sa.Column("order_hash", sa.String(), nullable=False), sa.Column("status", sa.String(), nullable=False), sa.UniqueConstraint("client_id","idempotency_key",name="uq_orders_client_idempotency"))
    op.create_index("ix_orders_client_id", "orders", ["client_id"])
    op.create_table("agent_executions", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("client_id", sa.String(), sa.ForeignKey("clients.id"), nullable=False), sa.Column("agent_name", sa.String(), nullable=False), sa.Column("day", sa.Integer(), nullable=False), sa.Column("instruction_version", sa.String(), nullable=False), sa.Column("status", sa.String(), nullable=False), sa.Column("input_json", sa.Text(), nullable=False), sa.Column("output_json", sa.Text(), nullable=False), sa.Column("error", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_execution_client_day", "agent_executions", ["client_id","day"])
    op.create_index("ix_agent_executions_client_id", "agent_executions", ["client_id"])
    op.create_table("audit_records", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("client_id", sa.String(), sa.ForeignKey("clients.id"), nullable=False), sa.Column("event_type", sa.String(), nullable=False), sa.Column("payload", sa.Text(), nullable=False), sa.Column("previous_hash", sa.String(64), nullable=False), sa.Column("record_hash", sa.String(64), nullable=False, unique=True), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_audit_records_client_id", "audit_records", ["client_id"])
    op.create_table("ledger_postings", sa.Column("id",sa.Integer(),primary_key=True),sa.Column("client_id",sa.String(),sa.ForeignKey("clients.id"),nullable=False),sa.Column("order_id",sa.String(),sa.ForeignKey("orders.id"),nullable=False),sa.Column("account",sa.String(),nullable=False),sa.Column("amount",sa.Numeric(24,8),nullable=False),sa.Column("transaction_id",sa.String(),nullable=False))
    op.create_index("ix_ledger_postings_client_id","ledger_postings",["client_id"])
    op.create_index("ix_ledger_postings_order_id","ledger_postings",["order_id"])
    op.create_index("ix_ledger_postings_transaction_id","ledger_postings",["transaction_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'yubi_app') THEN CREATE ROLE yubi_app NOLOGIN; END IF; END $$")
        op.execute("GRANT yubi_app TO yubi")
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO yubi_app")
        op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO yubi_app")
        op.execute("REVOKE UPDATE, DELETE ON TABLE audit_records, agent_executions, orders FROM yubi_app")

def downgrade():
    op.drop_table("ledger_postings"); op.drop_table("audit_records"); op.drop_table("agent_executions"); op.drop_table("orders"); op.drop_table("holdings"); op.drop_table("portfolios"); op.drop_table("clients")
