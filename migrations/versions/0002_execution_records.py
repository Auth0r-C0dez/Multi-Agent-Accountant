"""Immutable decision and execution records, plus T+1 settlement queue."""
from alembic import op
import sqlalchemy as sa

revision="0002_execution_records"
down_revision="0001_initial"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("decisions",sa.Column("id",sa.String(),primary_key=True),
        sa.Column("client_id",sa.String(),sa.ForeignKey("clients.id"),nullable=False),
        sa.Column("order_id",sa.String(),sa.ForeignKey("orders.id"),nullable=False),
        sa.Column("status",sa.String(),nullable=False),sa.Column("decision_json",sa.Text(),nullable=False),
        sa.Column("decision_hash",sa.String(64),nullable=False,unique=True),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_decisions_client_id","decisions",["client_id"])
    op.create_index("ix_decisions_order_id","decisions",["order_id"])
    op.create_table("executions",sa.Column("id",sa.String(),primary_key=True),
        sa.Column("client_id",sa.String(),sa.ForeignKey("clients.id"),nullable=False),
        sa.Column("order_id",sa.String(),sa.ForeignKey("orders.id"),nullable=False),
        sa.Column("quantity",sa.Numeric(24,8),nullable=False),sa.Column("fill_price",sa.Numeric(20,8),nullable=False),
        sa.Column("fee",sa.Numeric(20,8),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.CheckConstraint("quantity > 0",name="ck_execution_quantity_positive"))
    op.create_index("ix_executions_client_id","executions",["client_id"])
    op.create_index("ix_executions_order_id","executions",["order_id"])
    op.create_table("settlements",sa.Column("id",sa.String(),primary_key=True),
        sa.Column("client_id",sa.String(),sa.ForeignKey("clients.id"),nullable=False),
        sa.Column("portfolio_id",sa.String(),sa.ForeignKey("portfolios.id"),nullable=False),
        sa.Column("order_id",sa.String(),sa.ForeignKey("orders.id"),nullable=False),
        sa.Column("amount",sa.Numeric(24,8),nullable=False),sa.Column("due_date",sa.DateTime(timezone=True),nullable=False),
        sa.Column("settled",sa.Boolean(),nullable=False,server_default=sa.false()))
    for col,table in (("client_id","settlements"),("portfolio_id","settlements"),("order_id","settlements")):
        op.create_index(f"ix_settlements_{col}",table,[col])
    op.create_table("ruleset_audit",sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("version",sa.String(),nullable=False),sa.Column("actor",sa.String(),nullable=False),
        sa.Column("timestamp",sa.DateTime(timezone=True),nullable=False),sa.Column("previous_hash",sa.String(64),nullable=False),
        sa.Column("record_hash",sa.String(64),nullable=False,unique=True),sa.Column("payload",sa.Text(),nullable=False))
    if op.get_bind().dialect.name=="postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE ON settlements TO yubi_app")
        op.execute("GRANT SELECT, INSERT ON decisions, executions TO yubi_app")
        op.execute("GRANT SELECT, INSERT ON ruleset_audit TO yubi_app")
        op.execute("REVOKE UPDATE, DELETE ON decisions, executions, audit_records, agent_executions FROM yubi_app")
        op.execute("REVOKE UPDATE, DELETE ON ruleset_audit FROM yubi_app")

def downgrade():
    op.drop_table("ruleset_audit"); op.drop_table("settlements"); op.drop_table("executions"); op.drop_table("decisions")
