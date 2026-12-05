import hashlib, json
from datetime import datetime
from decimal import Decimal
from sqlalchemy import (Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from app.config import DATABASE_URL

class Base(DeclarativeBase): pass

class Client(Base):
    __tablename__ = "clients"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    portfolio: Mapped["Portfolio"] = relationship(back_populates="client", uselist=False)

class Portfolio(Base):
    __tablename__ = "portfolios"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), unique=True, index=True)
    cash: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    version: Mapped[int] = mapped_column(Integer, default=0)
    client: Mapped[Client] = relationship(back_populates="portfolio")
    __table_args__ = (CheckConstraint("cash >= 0", name="ck_portfolio_cash_nonnegative"),)

class Holding(Base):
    __tablename__ = "holdings"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(ForeignKey("portfolios.id"), index=True)
    asset_id: Mapped[str] = mapped_column(String, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    version: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint("portfolio_id", "asset_id"), CheckConstraint("quantity >= 0", name="ck_holding_quantity_nonnegative"),)

class OrderRow(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String)
    order_hash: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    __table_args__ = (UniqueConstraint("client_id", "idempotency_key", name="uq_orders_client_idempotency"),)

class AgentExecution(Base):
    __tablename__ = "agent_executions"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    agent_name: Mapped[str] = mapped_column(String)
    day: Mapped[int] = mapped_column(Integer)
    instruction_version: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    input_json: Mapped[str] = mapped_column(Text)
    output_json: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class AuditRecordRow(Base):
    __tablename__ = "audit_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    event_type: Mapped[str] = mapped_column(String)
    payload: Mapped[str] = mapped_column(Text)
    previous_hash: Mapped[str] = mapped_column(String(64))
    record_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class DecisionRow(Base):
    __tablename__="decisions"
    id: Mapped[str]=mapped_column(String,primary_key=True)
    client_id: Mapped[str]=mapped_column(ForeignKey("clients.id"),index=True)
    order_id: Mapped[str]=mapped_column(ForeignKey("orders.id"),index=True)
    status: Mapped[str]=mapped_column(String)
    decision_json: Mapped[str]=mapped_column(Text)
    decision_hash: Mapped[str]=mapped_column(String(64),unique=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))

class ExecutionRow(Base):
    __tablename__="executions"
    id: Mapped[str]=mapped_column(String,primary_key=True)
    client_id: Mapped[str]=mapped_column(ForeignKey("clients.id"),index=True)
    order_id: Mapped[str]=mapped_column(ForeignKey("orders.id"),index=True)
    quantity: Mapped[Decimal]=mapped_column(Numeric(24,8))
    fill_price: Mapped[Decimal]=mapped_column(Numeric(20,8))
    fee: Mapped[Decimal]=mapped_column(Numeric(20,8))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    __table_args__=(CheckConstraint("quantity > 0",name="ck_execution_quantity_positive"),)

class SettlementRow(Base):
    __tablename__="settlements"
    id: Mapped[str]=mapped_column(String,primary_key=True)
    client_id: Mapped[str]=mapped_column(ForeignKey("clients.id"),index=True)
    portfolio_id: Mapped[str]=mapped_column(ForeignKey("portfolios.id"),index=True)
    order_id: Mapped[str]=mapped_column(ForeignKey("orders.id"),index=True)
    amount: Mapped[Decimal]=mapped_column(Numeric(24,8))
    due_date: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    settled: Mapped[bool]=mapped_column(default=False)

class RulesetAuditRow(Base):
    __tablename__="ruleset_audit"
    id: Mapped[int]=mapped_column(primary_key=True)
    version: Mapped[str]=mapped_column(String)
    actor: Mapped[str]=mapped_column(String)
    timestamp: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    previous_hash: Mapped[str]=mapped_column(String(64))
    record_hash: Mapped[str]=mapped_column(String(64),unique=True)
    payload: Mapped[str]=mapped_column(Text)

class LedgerPosting(Base):
    __tablename__ = "ledger_postings"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("clients.id"), index=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    account: Mapped[str] = mapped_column(String)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    transaction_id: Mapped[str] = mapped_column(String, index=True)


class SimulationRunRow(Base):
    __tablename__ = "simulation_runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    seed: Mapped[int] = mapped_column(Integer)
    scenario: Mapped[str] = mapped_column(String, default="default")
    client_count: Mapped[int] = mapped_column(Integer)
    total_days: Mapped[int] = mapped_column(Integer)
    last_committed_day: Mapped[int] = mapped_column(Integer, default=0)
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    fault_rate: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String, default="PENDING")
    checkpoint_json: Mapped[str] = mapped_column(Text, default="{}")
    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SimulationEventRow(Base):
    __tablename__ = "simulation_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    simulation_id: Mapped[str] = mapped_column(String, index=True)
    day: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ClientMetricRow(Base):
    __tablename__ = "client_metrics"
    id: Mapped[int] = mapped_column(primary_key=True)
    simulation_id: Mapped[str] = mapped_column(String, index=True)
    client_id: Mapped[str] = mapped_column(String, index=True)
    day: Mapped[int] = mapped_column(Integer)
    valuation: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    daily_return: Mapped[float] = mapped_column(Float)
    sharpe: Mapped[float] = mapped_column(Float)
    drawdown: Mapped[float] = mapped_column(Float)
    drift: Mapped[float] = mapped_column(Float)
    inside_bands: Mapped[bool] = mapped_column(Boolean, default=True)


class InstructionVersionRow(Base):
    __tablename__ = "instruction_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(String, index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    parameters_json: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ManagedFileRow(Base):
    __tablename__ = "managed_files"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    category: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    storage_path: Mapped[str] = mapped_column(String)
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


Index("ix_execution_client_day", AgentExecution.client_id, AgentExecution.day)

@event.listens_for(AuditRecordRow,"before_update")
@event.listens_for(AuditRecordRow,"before_delete")
@event.listens_for(DecisionRow,"before_update")
@event.listens_for(DecisionRow,"before_delete")
@event.listens_for(ExecutionRow,"before_update")
@event.listens_for(ExecutionRow,"before_delete")
@event.listens_for(RulesetAuditRow,"before_update")
@event.listens_for(RulesetAuditRow,"before_delete")
def _immutable_financial_record(mapper, connection, target):
    raise ValueError(f"{target.__tablename__} rows are append-only")
engine = create_engine(DATABASE_URL, future=True)
if engine.dialect.name == "postgresql":
    @event.listens_for(engine, "connect")
    def _assume_application_role(dbapi_connection, connection_record):
        cursor=dbapi_connection.cursor()
        cursor.execute("SET ROLE yubi_app")
        cursor.close()
SessionLocal = sessionmaker(engine, expire_on_commit=False)
