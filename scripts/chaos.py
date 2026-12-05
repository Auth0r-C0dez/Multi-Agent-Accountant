import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app.simulation.simulator import run_simulation_eval


def main():
    parser = argparse.ArgumentParser(description="Run chaos fault-injection simulation.")
    parser.add_argument("--rate", type=float, default=0.05)
    parser.add_argument("--clients", type=int, default=20)
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    result = run_simulation_eval(
        seed=args.seed,
        clients=args.clients,
        days=args.days,
        fault_rate=args.rate,
        simulation_id=f"chaos-s{args.seed}-c{args.clients}-d{args.days}",
        export_results=True,
    )
    print(
        f"chaos complete: rate={args.rate} clients={args.clients} days={args.days} "
        f"injected={result['faults_injected']} blocked={result['faults_blocked']} "
        f"executed={result['faults_executed']} runtime_seconds={result['runtime_seconds']:.3f}"
    )
    if result["faults_executed"] != 0 or result["faults_blocked"] != result["faults_injected"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
