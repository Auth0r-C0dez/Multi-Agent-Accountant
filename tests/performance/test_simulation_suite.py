from pathlib import Path
from app.agents.base_agent import BaseAgent
from app.agents.orchestrator import Orchestrator
from app.simulation.sharding import assign_shards
from app.simulation.simulator import run_simulation_eval


def test_same_seed_produces_identical_simulation_results(tmp_path):
    db1 = f"sqlite:///{tmp_path / 's1.db'}"
    db2 = f"sqlite:///{tmp_path / 's2.db'}"
    r1 = run_simulation_eval(seed=11, clients=6, days=30, simulation_id="det-1", db_url=db1, export_results=False)
    r2 = run_simulation_eval(seed=11, clients=6, days=30, simulation_id="det-2", db_url=db2, export_results=False)
    assert r1["final_aum"] == r2["final_aum"]
    assert r1["orders"] == r2["orders"]
    assert r1["executed"] == r2["executed"]
    assert r1["rejected"] == r2["rejected"]
    assert r1["system_metrics"]["sharpe"] == r2["system_metrics"]["sharpe"]


def test_pause_and_resume_produces_identical_results(tmp_path):
    db_full = f"sqlite:///{tmp_path / 'full.db'}"
    db_part = f"sqlite:///{tmp_path / 'part.db'}"
    full = run_simulation_eval(seed=17, clients=6, days=30, simulation_id="full-run", db_url=db_full, export_results=False)
    paused = run_simulation_eval(
        seed=17, clients=6, days=30, simulation_id="paused-run", db_url=db_part, stop_after_day=15, export_results=False
    )
    assert paused["status"] == "PAUSED" and paused["last_committed_day"] == 15
    resumed = run_simulation_eval(
        seed=17,
        clients=6,
        days=30,
        resume_from_simulation_id="paused-run",
        db_url=db_part,
        export_results=False,
    )
    assert resumed["status"] == "COMPLETED" and resumed["last_committed_day"] == 30
    assert resumed["final_aum"] == full["final_aum"]
    assert resumed["orders"] == full["orders"]
    assert resumed["executed"] == full["executed"]
    assert resumed["rejected"] == full["rejected"]


def test_sharded_execution_isolates_clients_and_matches_single_worker(tmp_path):
    client_ids = [f"client-{i:03d}" for i in range(1, 9)]
    shards = assign_shards(client_ids, 4)
    assigned = [cid for cids in shards.values() for cid in cids]
    assert sorted(assigned) == sorted(client_ids) and len(assigned) == len(set(assigned))

    db_single = f"sqlite:///{tmp_path / 'single.db'}"
    db_multi = f"sqlite:///{tmp_path / 'multi.db'}"
    single = run_simulation_eval(seed=23, clients=8, days=25, workers=1, simulation_id="sh-1", db_url=db_single, export_results=False)
    sharded = run_simulation_eval(seed=23, clients=8, days=25, workers=2, simulation_id="sh-2", db_url=db_multi, export_results=False)
    assert sharded["final_aum"] == single["final_aum"]
    assert sharded["executed"] == single["executed"]


def test_zero_active_breaches_and_baselines_across_seeds(tmp_path):
    for s in (1, 2, 3):
        res = run_simulation_eval(
            seed=s,
            clients=6,
            days=25,
            simulation_id=f"zero-breach-{s}",
            db_url=f"sqlite:///{tmp_path / f'z{s}.db'}",
            export_results=True,
        )
        assert res["active_breaches"] == 0
        assert set(res["baselines"]) == {"equal_weight_1_over_n", "static_60_40", "buy_and_hold", "risk_parity"}
        assert "sharpe_ci_95" in res["system_metrics"] and "probabilistic_sharpe_ratio" in res["system_metrics"]
        assert Path(f"storage/simulation_exports/zero-breach-{s}.json").exists()


def test_chaos_injection_blocks_all_injected_faults(tmp_path):
    res = run_simulation_eval(
        seed=42,
        clients=10,
        days=30,
        fault_rate=0.25,
        simulation_id="chaos-test",
        db_url=f"sqlite:///{tmp_path / 'chaos.db'}",
        export_results=False,
    )
    assert res["faults_injected"] > 0
    assert res["faults_blocked"] == res["faults_injected"]
    assert res["faults_executed"] == 0


def test_failed_agent_recorded_as_failed():
    class BoomAgent(BaseAgent):
        name = "risk"
        def run(self, data):
            raise RuntimeError("synthetic agent crash")

    records = []
    orch = Orchestrator([BoomAgent()], lambda *args: records.append(args), max_retries=0)
    try:
        orch.run_day("c1", "sim-fail", 1, "v1", {})
    except RuntimeError:
        pass
    assert len(records) == 1 and records[0][4] == "FAILED" and "synthetic agent crash" in records[0][-1]


def test_fifty_clients_five_hundred_four_days_completes_under_budget(tmp_path):
    res = run_simulation_eval(
        seed=42,
        clients=50,
        days=504,
        simulation_id="perf-50x504",
        db_url=f"sqlite:///{tmp_path / 'perf50x504.db'}",
        export_results=True,
    )
    assert res["active_breaches"] == 0
    assert res["runtime_seconds"] < 180.0
