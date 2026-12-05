from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.database.models import ExecutionRow, OrderRow, SettlementRow
from app.dependencies import get_session

router = APIRouter(prefix="/api/trades", tags=["trades"])


@router.get("/orders")
def list_orders(
    client_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_session),
):
    q = session.query(OrderRow)
    if client_id:
        q = q.filter(or_(OrderRow.client_id == client_id, OrderRow.client_id.like(f"%:{client_id}")))
    if status:
        q = q.filter_by(status=status)
    rows = q.limit(limit).all()
    return {
        "orders": [
            {
                "id": r.id,
                "client_id": r.client_id,
                "idempotency_key": r.idempotency_key,
                "order_hash": r.order_hash,
                "status": r.status,
            }
            for r in rows
        ]
    }


@router.get("/executions")
def list_executions(
    client_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_session),
):
    q = session.query(ExecutionRow)
    if client_id:
        q = q.filter(or_(ExecutionRow.client_id == client_id, ExecutionRow.client_id.like(f"%:{client_id}")))
    rows = q.order_by(ExecutionRow.created_at.desc()).limit(limit).all()
    return {
        "executions": [
            {
                "id": r.id,
                "client_id": r.client_id,
                "order_id": r.order_id,
                "quantity": str(r.quantity),
                "fill_price": str(r.fill_price),
                "fee": str(r.fee),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/settlements")
def list_settlements(
    client_id: str | None = Query(default=None),
    settled: bool | None = Query(default=None),
    session: Session = Depends(get_session),
):
    q = session.query(SettlementRow)
    if client_id:
        q = q.filter(or_(SettlementRow.client_id == client_id, SettlementRow.client_id.like(f"%:{client_id}")))
    if settled is not None:
        q = q.filter_by(settled=settled)
    rows = q.all()
    return {
        "settlements": [
            {
                "id": r.id,
                "client_id": r.client_id,
                "order_id": r.order_id,
                "amount": str(r.amount),
                "due_date": r.due_date.isoformat(),
                "settled": r.settled,
            }
            for r in rows
        ]
    }
