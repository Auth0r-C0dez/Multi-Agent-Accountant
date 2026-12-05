import csv
import io
import json
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session
from app.database.models import ClientMetricRow, SimulationRunRow
from app.dependencies import get_session

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _latest_summary(session: Session) -> dict:
    row = session.query(SimulationRunRow).order_by(SimulationRunRow.updated_at.desc()).first()
    if row is None or not row.summary_json:
        return {}
    return json.loads(row.summary_json)


@router.get("/performance")
def get_performance(session: Session = Depends(get_session)):
    summary = _latest_summary(session)
    sim_id = summary.get("simulation_id")
    equity_curve = []
    drawdown_series = []
    monthly_returns = []
    if sim_id:
        rows = (
            session.query(ClientMetricRow)
            .filter_by(simulation_id=sim_id)
            .order_by(ClientMetricRow.day.asc())
            .all()
        )
        by_day: dict[int, list[float]] = {}
        for r in rows:
            by_day.setdefault(r.day, []).append(float(r.daily_return))
        wealth = 1.0
        peak = 1.0
        month_accum = 1.0
        for idx, day in enumerate(sorted(by_day), start=1):
            avg_r = sum(by_day[day]) / len(by_day[day])
            wealth *= 1.0 + avg_r
            peak = max(peak, wealth)
            dd = (peak - wealth) / peak if peak > 0 else 0.0
            equity_curve.append({"day": day, "wealth": round(wealth, 6)})
            drawdown_series.append({"day": day, "drawdown": round(dd, 6)})
            month_accum *= 1.0 + avg_r
            if idx % 21 == 0:
                monthly_returns.append({"month": idx // 21, "return": round(month_accum - 1.0, 6)})
                month_accum = 1.0
    return {
        "simulation_id": sim_id,
        "system_metrics": summary.get("system_metrics", {}),
        "final_aum": summary.get("final_aum", 0.0),
        "equity_curve": equity_curve,
        "drawdown_series": drawdown_series,
        "monthly_returns": monthly_returns,
    }


@router.get("/baselines")
def get_baselines(session: Session = Depends(get_session)):
    summary = _latest_summary(session)
    return {
        "simulation_id": summary.get("simulation_id"),
        "baselines": summary.get("baselines", {}),
    }


@router.get("/export")
def export_analytics(format: str = Query(default="json", pattern="^(json|csv)$"), session: Session = Depends(get_session)):
    summary = _latest_summary(session)
    if format == "json":
        return Response(content=json.dumps(summary, indent=2), media_type="application/json")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["strategy", "sharpe", "sortino", "calmar", "max_drawdown", "annualized_return"])
    sys_m = summary.get("system_metrics") or {}
    if sys_m:
        writer.writerow([
            "system",
            sys_m.get("sharpe", 0.0),
            sys_m.get("sortino", 0.0),
            sys_m.get("calmar", 0.0),
            sys_m.get("max_drawdown", 0.0),
            sys_m.get("annualized_return", 0.0),
        ])
    for name, b in (summary.get("baselines") or {}).items():
        writer.writerow([
            name,
            b.get("sharpe", 0.0),
            b.get("sortino", 0.0),
            b.get("calmar", 0.0),
            b.get("max_drawdown", 0.0),
            b.get("annualized_return", 0.0),
        ])
    return Response(content=buf.getvalue(), media_type="text/csv")
