import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app.simulation.simulator import run_multi_seed_eval, run_simulation_eval


def main():
    parser = argparse.ArgumentParser(description="Run full portfolio simulation evaluation.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--seeds", type=int, default=None, help="Run N seeds starting from --seed")
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--days", type=int, default=504)
    parser.add_argument("--scenario", type=str, default="default")
    parser.add_argument("--fault-rate", type=float, default=0.0)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    if args.seeds is not None:
        result = run_multi_seed_eval(
            seeds=args.seeds,
            clients=args.clients,
            days=args.days,
            scenario=args.scenario,
            fault_rate=args.fault_rate,
            workers=args.workers,
        )
        print(
            f"multi-seed eval complete: seeds={result['seeds']} clients={result['clients']} days={result['days']} "
            f"executed={result['total_executed']} rejected={result['total_rejected']} "
            f"active_breaches={result['total_active_breaches']} mean_final_aum={result['mean_final_aum']:.2f} "
            f"mean_sharpe={result['mean_sharpe']:.4f} runtime_seconds={result['runtime_seconds']:.3f}"
        )
    else:
        result = run_simulation_eval(
            seed=args.seed,
            clients=args.clients,
            days=args.days,
            scenario=args.scenario,
            fault_rate=args.fault_rate,
            workers=args.workers,
        )
        print(
            f"eval complete: seed={result['seed']} clients={result['clients']} days={result['days']} "
            f"orders={result['orders']} executed={result['executed']} rejected={result['rejected']} "
            f"active_breaches={result['active_breaches']} passive_breaches={result['passive_breaches']} "
            f"passive_time_to_cure_avg_days={result['passive_time_to_cure_avg_days']:.2f} "
            f"final_aum={result['final_aum']:.2f} sharpe={result['system_metrics']['sharpe']:.4f} "
            f"runtime_seconds={result['runtime_seconds']:.3f}"
        )


if __name__ == "__main__":
    main()
