from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.database.models import Holding, LedgerPosting, Portfolio
from app.dependencies import get_session

router = APIRouter(prefix="/api/portfolios", tags=["portfolios"])


def _resolve_portfolio(session: Session, identifier: str) -> Portfolio | None:
    pf = session.query(Portfolio).filter(or_(Portfolio.client_id == identifier, Portfolio.id == identifier)).first()
    if pf is not None:
        return pf
    return session.query(Portfolio).filter(Portfolio.client_id.like(f"%:{identifier}")).order_by(Portfolio.id.desc()).first()


@router.get("")
def list_portfolios(session: Session = Depends(get_session)):
    rows = session.query(Portfolio).all()
    return {
        "portfolios": [
            {"id": p.id, "client_id": p.client_id, "cash": str(p.cash), "version": p.version}
            for p in rows
        ]
    }


@router.get("/{client_id}")
def get_portfolio(client_id: str, session: Session = Depends(get_session)):
    pf = _resolve_portfolio(session, client_id)
    if pf is None:
        raise HTTPException(status_code=404, detail=f"portfolio not found for {client_id}")
    holdings = session.query(Holding).filter_by(portfolio_id=pf.id).all()
    return {
        "id": pf.id,
        "client_id": pf.client_id,
        "cash": str(pf.cash),
        "version": pf.version,
        "holdings": [{"asset_id": h.asset_id, "quantity": str(h.quantity), "version": h.version} for h in holdings],
    }


@router.get("/{client_id}/holdings")
def get_holdings(client_id: str, session: Session = Depends(get_session)):
    pf = _resolve_portfolio(session, client_id)
    if pf is None:
        raise HTTPException(status_code=404, detail=f"portfolio not found for {client_id}")
    holdings = session.query(Holding).filter_by(portfolio_id=pf.id).all()
    return {"client_id": pf.client_id, "holdings": [{"asset_id": h.asset_id, "quantity": str(h.quantity)} for h in holdings]}


@router.get("/{client_id}/transactions")
def get_transactions(client_id: str, session: Session = Depends(get_session)):
    pf = _resolve_portfolio(session, client_id)
    target_cid = pf.client_id if pf else client_id
    postings = session.query(LedgerPosting).filter_by(client_id=target_cid).order_by(LedgerPosting.id.desc()).limit(200).all()
    return {
        "client_id": target_cid,
        "transactions": [
            {
                "id": p.id,
                "order_id": p.order_id,
                "account": p.account,
                "amount": str(p.amount),
                "transaction_id": p.transaction_id,
            }
            for p in postings
        ],
    }
