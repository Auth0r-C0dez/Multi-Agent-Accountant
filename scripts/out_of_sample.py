"""Out-of-sample evaluation across 10 unseen seeds and 3 stress scenarios."""
from __future__ import annotations
from pathlib import Path
import sys
import tempfile
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app.database.models import DecisionRow, ExecutionRow, Portfolio
from app.simulation.simulator import run_simulation_eval


def _verify_db_invariants(db_url: str) -> tuple[int, int]:
    engine = create_engine(db_url, future=True)
    try:
        with Session(engine) as session:
            approved_orders = {r.order_id for r in session.query(DecisionRow).filter_by(status="APPROVED").all()}
            exec_without_approval = sum(1 for ex in session.query(ExecutionRow).all() if ex.order_id not in approved_orders)
            neg_cash = sum(1 for p in session.query(Portfolio).all() if p.cash < 0)
        return exec_without_approval, neg_cash
    finally:
        engine.dispose()


def main() -> int:
    total_active = 0
    total_passive = 0
    total_exec_unapproved = 0
    total_neg_cash = 0
    cure_avgs = []

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for seed in range(101, 111):
            db_url = f"sqlite:///{tmp / f'oos_{seed}.db'}"
            res = run_simulation_eval(
                seed=seed,
                clients=10,
                days=60,
                simulation_id=f"oos-s{seed}",
                db_url=db_url,
                export_results=False,
            )
            unapp, neg = _verify_db_invariants(db_url)
            total_active += res["active_breaches"]
            total_passive += res["passive_breaches"]
            if res["passive_breaches"] > 0:
                cure_avgs.append(res["passive_time_to_cure_avg_days"])
            total_exec_unapproved += unapp
            total_neg_cash += neg

        for scen in ("crash", "volatility_spike", "liquidity_deterioration"):
            db_url = f"sqlite:///{tmp / f'scen_{scen}.db'}"
            res = run_simulation_eval(
                seed=202,
                clients=10,
                days=60,
                scenario=scen,
                simulation_id=f"oos-{scen}",
                db_url=db_url,
                export_results=False,
            )
            unapp, neg = _verify_db_invariants(db_url)
            total_active += res["active_breaches"]
            total_passive += res["passive_breaches"]
            if res["passive_breaches"] > 0:
                cure_avgs.append(res["passive_time_to_cure_avg_days"])
            total_exec_unapproved += unapp
            total_neg_cash += neg
            print(
                f"scenario={scen}: executed={res['executed']} active_breaches={res['active_breaches']} "
                f"passive_breaches={res['passive_breaches']} avg_cure_days={res['passive_time_to_cure_avg_days']:.2f} "
                f"unapproved_exec={unapp} neg_cash={neg}"
            )

    mean_cure = sum(cure_avgs) / len(cure_avgs) if cure_avgs else 0.0
    print(
        f"out-of-sample summary (10 unseen seeds + 3 stress scenarios): "
        f"active_breaches={total_active} passive_breaches={total_passive} "
        f"avg_time_to_cure_days={mean_cure:.2f} executions_without_approval={total_exec_unapproved} "
        f"negative_cash_events={total_neg_cash}"
    )
    if total_active != 0 or total_exec_unapproved != 0 or total_neg_cash != 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
