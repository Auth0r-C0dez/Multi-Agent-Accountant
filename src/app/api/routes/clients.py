from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
import numpy as np
from app.agents.profiling.generator import generate_client_profiles
from app.agents.profiling.profiler import assess_profile
from app.database.models import Client, ClientMetricRow, Holding, Portfolio, SimulationRunRow
from app.dependencies import get_session
from app.market.generator import generate_market_data, load_asset_universe
from app.risk.engine import evaluate_portfolio

router = APIRouter(prefix="/api/clients", tags=["clients"])
_DEFAULT_PROFILES = {p["client_id"]: p for p in generate_client_profiles(seed=42, count=50, as_of=date(2026, 1, 2))}


def _resolve_profile(client_id: str):
    if client_id in _DEFAULT_PROFILES:
        return _DEFAULT_PROFILES[client_id]
    suffix = client_id.split(":")[-1]
    if suffix in _DEFAULT_PROFILES:
        return _DEFAULT_PROFILES[suffix]
    return None


def _latest_sim_client_map(session: Session) -> tuple[dict[str, str], dict[str, float]]:
    """Map logical client_id -> latest simulation db_cid and latest valuation."""
    latest_run = session.query(SimulationRunRow).order_by(SimulationRunRow.updated_at.desc()).first()
    if latest_run is None:
        return {}, {}
    rows = (
        session.query(ClientMetricRow)
        .filter_by(simulation_id=latest_run.id)
        .order_by(ClientMetricRow.day.asc())
        .all()
    )
    cid_map: dict[str, str] = {}
    val_map: dict[str, float] = {}
    for r in rows:
        logical = r.client_id.split(":")[-1]
        cid_map[logical] = r.client_id
        val_map[logical] = float(r.valuation)
    return cid_map, val_map


def _resolve_db_portfolio(session: Session, client_id: str, cid_map: dict[str, str] | None = None) -> Portfolio | None:
    pf = session.query(Portfolio).filter_by(client_id=client_id).one_or_none()
    if pf is not None:
        return pf
    cmap = cid_map if cid_map is not None else _latest_sim_client_map(session)[0]
    mapped = cmap.get(client_id)
    if mapped:
        pf = session.query(Portfolio).filter_by(client_id=mapped).one_or_none()
        if pf is not None:
            return pf
    return session.query(Portfolio).filter(Portfolio.client_id.like(f"%:{client_id}")).order_by(Portfolio.id.desc()).first()


@router.get("")
def list_clients(q: str | None = Query(default=None), session: Session = Depends(get_session)):
    db_clients = {c.id for c in session.query(Client).all()}
    cid_map, val_map = _latest_sim_client_map(session)
    all_pfs = {p.client_id: p for p in session.query(Portfolio).all()}
    items = []
    for cid, prof in _DEFAULT_PROFILES.items():
        if q and q.lower() not in cid.lower() and q.lower() not in prof["name"].lower():
            continue
        assessment = assess_profile(prof, as_of=date(2026, 1, 2))
        mapped_cid = cid_map.get(cid, cid)
        pf = all_pfs.get(cid) or all_pfs.get(mapped_cid)
        capital = val_map.get(cid, float(pf.cash) if pf else prof["capital"])
        items.append(
            {
                "client_id": cid,
                "name": prof["name"],
                "objective": prof["objective"],
                "capital": capital,
                "status": assessment.status,
                "effective_risk_score": assessment.effective_risk_score,
                "risk_category": assessment.risk_category,
                "in_database": (cid in db_clients) or (mapped_cid in db_clients),
            }
        )
    return {"clients": items, "total": len(items)}


@router.get("/{client_id}")
def get_client(client_id: str, session: Session = Depends(get_session)):
    prof = _resolve_profile(client_id)
    cid_map, _ = _latest_sim_client_map(session)
    target_cid = cid_map.get(client_id, client_id)
    db_client = session.query(Client).filter_by(id=client_id).one_or_none() or session.query(Client).filter_by(id=target_cid).one_or_none()
    if prof is None and db_client is None:
        raise HTTPException(status_code=404, detail=f"client not found: {client_id}")
    assessment = assess_profile(prof, as_of=date(2026, 1, 2)) if prof else None
    pf = _resolve_db_portfolio(session, client_id, cid_map)
    resolved_cid = pf.client_id if pf else target_cid
    holdings = session.query(Holding).filter_by(portfolio_id=pf.id).all() if pf else []
    metrics = (
        session.query(ClientMetricRow)
        .filter_by(client_id=resolved_cid)
        .order_by(ClientMetricRow.day.desc())
        .limit(30)
        .all()
    )
    return {
        "client_id": client_id,
        "resolved_client_id": resolved_cid,
        "profile": prof,
        "assessment": assessment.model_dump(mode="json") if assessment else None,
        "portfolio": {"cash": str(pf.cash), "version": pf.version} if pf else None,
        "holdings": [{"asset_id": h.asset_id, "quantity": str(h.quantity)} for h in holdings],
        "recent_metrics": [
            {"day": m.day, "valuation": str(m.valuation), "sharpe": m.sharpe, "drawdown": m.drawdown, "drift": m.drift}
            for m in metrics
        ],
    }


@router.get("/{client_id}/policy")
def get_client_policy(client_id: str):
    prof = _resolve_profile(client_id)
    if prof is None:
        raise HTTPException(status_code=404, detail=f"client profile not found: {client_id}")
    assessment = assess_profile(prof, as_of=date(2026, 1, 2))
    return assessment.model_dump(mode="json")


@router.get("/{client_id}/risk")
def get_client_risk(client_id: str, session: Session = Depends(get_session)):
    prof = _resolve_profile(client_id)
    if prof is None:
        raise HTTPException(status_code=404, detail=f"client not found: {client_id}")
    assessment = assess_profile(prof, as_of=date(2026, 1, 2))
    market = generate_market_data(seed=42, days=60)
    universe = {a["id"]: a for a in load_asset_universe()["assets"]}
    sample_assets = ["EQ01", "GOV03", "CORP02", "MM01"]
    idx = [list(market.asset_ids).index(a) for a in sample_assets]
    ret = market.returns[:, idx]
    policy = assessment.policy
    weights = [
        policy.target_allocation.get("equity", 0.25),
        policy.target_allocation.get("fixed_income", 0.5) * 0.6,
        policy.target_allocation.get("fixed_income", 0.5) * 0.4,
        policy.target_allocation.get("money_market", 0.25),
    ] if policy else [0.0, 0.0, 0.0, 1.0]
    pf = _resolve_db_portfolio(session, client_id)
    val = float(pf.cash) if pf else prof["capital"]
    report = evaluate_portfolio(
        weights=weights,
        returns=ret,
        assets=[{"id": a, "type": universe[a]["type"], "sector": universe[a].get("sector", "other")} for a in sample_assets],
        portfolio_value=val,
        limits={"max_var_fraction": 0.25, "max_cvar_fraction": 0.35},
    )
    return {"client_id": client_id, "risk_report": report}
