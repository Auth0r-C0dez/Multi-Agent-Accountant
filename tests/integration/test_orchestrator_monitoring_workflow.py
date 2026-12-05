from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.base_agent import BaseAgent
from app.agents.orchestrator import FrozenInstructionSnapshot, Orchestrator
from app.agents.profiling.generator import generate_client_profiles
from app.agents.profiling.profiler import assess_profile
from app.agents.simple_agents import (
    ComplianceAgent,
    ExecutionAgent,
    MarketAgent,
    MonitoringAgent,
    OptimizationAgent,
    ProfilingAgent,
    RiskAgent,
)
from app.compliance.breaches import clear_circuit_breaker, trigger_circuit_breaker
from app.compliance.governance import ruleset_hash
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import DEFAULT_RULESET
from app.database.models import AgentExecution, AuditRecordRow, Base, Client, Portfolio
from app.execution.executor import Executor
from app.execution.settlement import settle_due
from app.market.analysis import MarketAnalysisEngine
from app.market.generator import generate_market_data, load_asset_universe
from app.market.pit_view import PointInTimeView
from app.schemas.contracts import Basket, Order, StateSnapshot


def test_full_seven_agent_workflow_on_five_clients_sixty_days():
    as_of = date(2026, 1, 1)
    market_path = generate_market_data(seed=19, days=65)
    universe = {a["id"]: a for a in load_asset_universe()["assets"]}
    asset_ids = list(market_path.asset_ids)
    # Pick 6 representative liquid assets + CASH for fast deterministic optimization.
    trade_assets = ["EQ01", "EQ04", "GOV02", "GOV04", "CORP02", "MM01"]
    trade_classes = [universe[a]["type"] if universe[a]["type"] in ("equity", "money_market") else "fixed_income" for a in trade_assets]

    # Pick 5 valid client profiles.
    raw_profiles = [p for p in generate_client_profiles(seed=42, count=12, as_of=as_of) if assess_profile(p, as_of).status == "VALID"][:5]
    assert len(raw_profiles) == 5

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)

    secret = "integration-4a-secret"
    daily_ruleset = {**DEFAULT_RULESET, "version": "sim-daily-v1", "approval_ttl_seconds": 5 * 86400}
    daily_ruleset_hash = ruleset_hash(daily_ruleset)
    shared_market_engine = MarketAnalysisEngine(minimum_regime_dwell=5)
    frozen_instructions = FrozenInstructionSnapshot(
        versions={
            "profiling": "4A.1",
            "market": "4A.1",
            "optimization": "4A.1",
            "risk": "4A.1",
            "compliance": "4A.1",
            "execution": "4A.1",
            "monitoring": "4A.1",
        },
        parameters={"optimization": {"rebalance_threshold": 0.04}},
    )

    def persist_execution(agent_name, client_id, day, instruction_version, status, input_data, output_data, created_at, error=None):
        import json
        session.add(
            AgentExecution(
                client_id=client_id,
                agent_name=agent_name,
                day=day,
                instruction_version=instruction_version,
                status=status,
                input_json=json.dumps(input_data, default=str),
                output_json=json.dumps(output_data, default=str),
                error=error,
                created_at=created_at,
            )
        )

    agents = [
        ProfilingAgent(),
        MarketAgent(analysis_engine=shared_market_engine),
        OptimizationAgent(),
        RiskAgent(),
        ComplianceAgent(),
        ExecutionAgent(),
        MonitoringAgent(),
    ]
    orchestrator = Orchestrator(agents, persist_execution, instruction_snapshot=frozen_instructions)

    client_state = {}
    for prof in raw_profiles:
        cid = prof["client_id"]
        init_cash = Decimal("100000.00")
        session.add(Client(id=cid))
        session.add(Portfolio(id=f"pf-{cid}", client_id=cid, cash=init_cash, version=0))
        client_state[cid] = {
            "profile": prof,
            "executor": Executor(cid, init_cash, secret=secret),
            "pending": None,
            "prev_regime": None,
            "prev_value": Decimal("100000.00"),
            "returns": [],
            "target_weights": {},
            "rebalance_recommended": False,
            "consecutive_rejections": 0,
            "costs": 0.0,
        }
    session.flush()

    bench_returns = []
    start_dt = datetime(2026, 1, 2, tzinfo=timezone.utc)
    for day in range(1, 61):
        day_dt = start_dt + timedelta(days=day)
        pit_view = PointInTimeView(market_path, day=day)
        shared_snapshot = shared_market_engine.build_snapshot(pit_view)
        # Benchmark return on EQ01/GOV02 equal-weight
        eq_idx = asset_ids.index("EQ01")
        gov_idx = asset_ids.index("GOV02")
        bench_r = 0.5 * float(market_path.returns[day - 1, eq_idx]) + 0.5 * float(market_path.returns[day - 1, gov_idx])
        bench_returns.append(bench_r)

        day_prices = {a: Decimal(str(round(shared_snapshot.prices[a], 4))) for a in trade_assets}
        ret_matrix = np.column_stack([np.asarray(shared_snapshot.returns[a], dtype=float) for a in trade_assets]) if day >= 2 else np.zeros((2, len(trade_assets)))

        for prof in raw_profiles:
            cid = prof["client_id"]
            st = client_state[cid]
            settle_due(session, cid, day_dt)
            db_pf = session.query(Portfolio).filter_by(client_id=cid).one()
            st["executor"].cash = Decimal(db_pf.cash)
            st["executor"].version = db_pf.version

            assessment = assess_profile(prof, as_of=as_of)
            policy = assessment.policy
            regime_changed = st["prev_regime"] is not None and st["prev_regime"] != shared_snapshot.regime
            st["prev_regime"] = shared_snapshot.regime

            total_val = st["executor"].cash + sum(
                (qty * day_prices.get(a, Decimal("0")) for a, qty in st["executor"].quantities.items()),
                Decimal("0"),
            )
            actual_w = {
                a: float((st["executor"].quantities.get(a, Decimal("0")) * day_prices[a]) / total_val)
                if total_val > 0 else 0.0
                for a in trade_assets
            }
            drift = max((abs(actual_w[a] - st["target_weights"].get(a, 0.0)) for a in trade_assets), default=0.0) if st["target_weights"] else 0.0

            payload = {
                "client_profile": prof,
                "as_of": as_of,
                "shared_market_snapshot": shared_snapshot,
                "market": {
                    "day": day,
                    "prices": {a: str(day_prices[a]) for a in trade_assets},
                    "quarantined_assets": shared_snapshot.quarantined_assets,
                },
                "initial_review": day == 1,
                "portfolio_drift": drift,
                "rebalance_threshold": 0.04,
                "policy_changed": False,
                "regime_changed": regime_changed,
                "scheduled_review": day % 20 == 0,
                "monitoring_recommended": st["rebalance_recommended"],
                "portfolio_value": float(total_val),
                "previous_value": float(st["prev_value"]),
                "client_return_history": list(st["returns"]),
                "benchmark_return_history": list(bench_returns),
                "target_weights": dict(st["target_weights"]),
                "consecutive_rejections": st["consecutive_rejections"],
                "cumulative_costs": st["costs"],
                "decision_time": day_dt,
                "hmac_secret": secret,
                "ruleset": daily_ruleset,
                "ruleset_hash": daily_ruleset_hash,
                "executor": st["executor"],
                "db_session": session,
                "restricted_assets": list(policy.restricted_assets),
                "quarantined_assets": list(shared_snapshot.quarantined_assets),
                "defer_current_bar_to_next_bar": True,
                "pending_execution": st["pending"],
                "fill_prices": day_prices,
                "fill_price": day_prices[trade_assets[0]],
            }

            if day >= 2 and (day == 1 or drift > 0.04 or regime_changed or day % 20 == 0 or st["rebalance_recommended"]):
                # Build an optimization request + risk + compliance basket when triggered.
                sub_idx = [asset_ids.index(a) for a in trade_assets]
                sub_cov = np.asarray(shared_snapshot.covariance, dtype=float)[np.ix_(sub_idx, sub_idx)]
                sub_mu = [shared_snapshot.expected_returns[a] for a in trade_assets]
                scen = ret_matrix[-min(30, len(ret_matrix)):]
                if len(scen) < 30:
                    scen = np.tile(scen, (30 // len(scen) + 1, 1))[:30]
                payload["optimization_request"] = {
                    "asset_ids": trade_assets,
                    "asset_classes": trade_classes,
                    "expected_returns": sub_mu,
                    "covariance": sub_cov,
                    "uncertainty_covariance": sub_cov * 0.05,
                    "initial_weights": [actual_w[a] for a in trade_assets],
                    "trading_costs": [0.0002] * len(trade_assets),
                    "impact_coefficients": [0.0001] * len(trade_assets),
                    "asset_min": [0.0] * len(trade_assets),
                    "asset_max": [policy.concentration_cap] * len(trade_assets),
                    "single_position_cap": policy.concentration_cap,
                    "class_min": {c: policy.asset_class_min.get(c, 0.0) for c in set(trade_classes)},
                    "class_max": {c: policy.asset_class_max.get(c, 1.0) for c in set(trade_classes)},
                    "permitted_assets": [
                        a for a, cls in zip(trade_assets, trade_classes)
                        if cls in policy.permitted_asset_classes and universe[a]["product_risk_band"] <= assessment.effective_risk_score
                    ],
                    "restricted_assets": list(policy.restricted_assets) + list(shared_snapshot.quarantined_assets),
                    "liquid_asset_mask": [1.0 if cls in ("fixed_income", "money_market") else 0.5 for cls in trade_classes],
                    "liquidity_floor": 0.0,
                    "turnover_cap": 0.4,
                    "cvar_limit": 0.5,
                    "scenario_returns": scen,
                    "market_data_version": shared_snapshot.data_version,
                    "holdings_version": str(st["executor"].version),
                    "current_prices": {a: float(day_prices[a]) for a in trade_assets},
                    "current_shares": {a: int(st["executor"].quantities.get(a, Decimal("0"))) for a in trade_assets},
                    "portfolio_value": float(total_val),
                    "cash": float(st["executor"].cash),
                }
                # Build an affordable, suitable test order when no pending execution occupies the version.
                if st["pending"] is None and st["executor"].cash > Decimal("1000"):
                    eligible_suitable = [
                        a for a in trade_assets
                        if a not in policy.restricted_assets
                        and a not in shared_snapshot.quarantined_assets
                        and universe[a]["product_risk_band"] <= assessment.effective_risk_score
                    ]
                    if eligible_suitable:
                        pick = eligible_suitable[0]
                        px = day_prices[pick]
                        order = Order(
                            order_id=f"ord-{cid}-{day}",
                            client_id=cid,
                            asset_id=pick,
                            side="BUY",
                            quantity=Decimal("5"),
                            limit_price=px,
                            fee=Decimal("0"),
                            slippage_cap=Decimal("50"),
                            idempotency_key=f"idem-{cid}-{day}",
                            portfolio_version=st["executor"].version,
                            market_version=shared_snapshot.data_version,
                            ruleset_hash=daily_ruleset_hash,
                            order_hash="pending",
                        )
                        order = order.model_copy(update={"order_hash": order_hash(order)})
                        payload["basket"] = Basket(client_id=cid, orders=[order])
                        payload["state_snapshot"] = StateSnapshot(
                            client_id=cid,
                            portfolio_version=st["executor"].version,
                            cash=st["executor"].cash,
                            quantities=dict(st["executor"].quantities),
                            prices=day_prices,
                            restricted_assets=set(policy.restricted_assets),
                            eligible_assets=set(trade_assets),
                            quarantined_assets=set(shared_snapshot.quarantined_assets),
                            client_risk_band=assessment.effective_risk_score,
                            product_risk_bands={a: universe[a]["product_risk_band"] for a in trade_assets},
                            market_version=shared_snapshot.data_version,
                            price_tolerance=Decimal("0.25"),
                        )
                        payload["weights"] = [1.0 if a == pick else 0.0 for a in trade_assets]
                        payload["current_weights"] = [actual_w[a] for a in trade_assets]
                        payload["returns"] = scen
                        payload["asset_metadata"] = [{"id": a, "type": universe[a]["type"], "sector": universe[a].get("sector", "other")} for a in trade_assets]
                        payload["limits"] = {"max_var_fraction": 1.0, "max_cvar_fraction": 1.0}

            outputs = orchestrator.run_day(cid, "sim-4a", day, shared_snapshot.data_version, payload)
            st["pending"] = outputs["execution"].get("queued_next_bar")
            mon = outputs["monitoring"]
            assert "valuation" in mon and "sharpe" in mon and "benchmark_relative_return" in mon
            st["returns"].append(mon["daily_return"])
            st["prev_value"] = Decimal(mon["value"])
            st["rebalance_recommended"] = mon["rebalance_recommended"]
            st["consecutive_rejections"] = mon["consecutive_rejections"]
            if day == 2 and outputs["optimization"]["proposal"].get("triggered"):
                opt = outputs["optimization"]["proposal"].get("optimization", {})
                if opt.get("status") == "OPTIMAL":
                    st["target_weights"] = opt["target_weights"]

    session.commit()
    # Shared daily snapshot: built once per day (60 times across 5 clients * 60 days = 300 client-days).
    assert shared_market_engine.build_count == 60
    assert session.query(AgentExecution).filter_by(status="SUCCEEDED").count() == 5 * 60 * 7
    assert session.query(AgentExecution).filter_by(instruction_version="4A.1").count() == 5 * 60 * 7
    assert len(orchestrator.messages) == 5 * 60 * 7
    assert session.query(AuditRecordRow).count() > 0


def test_orchestrator_retries_only_idempotent_agents_and_validates_dependencies():
    class FlakyMarket(BaseAgent):
        name = "market"
        def __init__(self): self.calls = 0
        def run(self, data):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient read error")
            return {"status": "SUCCEEDED", "payload": {"ok": True}}

    class FlakyExecution(BaseAgent):
        name = "execution"
        def __init__(self): self.calls = 0
        def run(self, data):
            self.calls += 1
            raise RuntimeError("execution write error")

    persisted = []
    flaky_mkt = FlakyMarket()
    orch = Orchestrator([flaky_mkt], lambda *args: persisted.append(args), max_retries=1)
    out = orch.run_day("c1", "s1", 1, "v1", {})
    assert out["market"]["ok"] is True and flaky_mkt.calls == 2

    flaky_exec = FlakyExecution()
    orch2 = Orchestrator([flaky_exec], lambda *args: persisted.append(args), max_retries=2)
    with pytest.raises(RuntimeError, match="execution write error"):
        orch2.run_day("c1", "s1", 1, "v1", {})
    # Execution is non-idempotent for blind retries: must run exactly once and persist FAILED.
    assert flaky_exec.calls == 1
    assert persisted[-1][4] == "FAILED"

    # Dependency order violation rejected.
    with pytest.raises(ValueError, match="depends on"):
        Orchestrator([ExecutionAgent(), ComplianceAgent()], lambda *args: None)


def test_monitoring_detects_drawdown_halt_and_requires_human_clear():
    mon = MonitoringAgent()
    from app.schemas.contracts import AgentInput
    out = mon.run(
        AgentInput(
            client_id="c1",
            simulation_id="s1",
            day=5,
            snapshot_version="v5",
            payload={
                "portfolio_value": "700",
                "return": "-0.30",
                "client_return_history": [0.0, -0.30],
                "benchmark_return_history": [0.01, 0.01],
                "drawdown_halt_threshold": 0.25,
                "market": {"prices": {}, "quarantined_assets": ["A"] * 12},
                "global_quarantine_halt_threshold": 10,
            },
        )
    )
    assert out.payload["circuit_breaker"]["client_halt"] is True
    assert out.payload["circuit_breaker"]["global_halt"] is True
    assert "abnormal_loss" in out.payload["alerts"]

    now = datetime(2026, 1, 5, tzinfo=timezone.utc)
    halted = trigger_circuit_breaker("c1", "drawdown_limit", now)
    with pytest.raises(PermissionError, match="human"):
        clear_circuit_breaker(halted, "agent:monitoring", is_human=False, reason="auto", now=now)
    cleared = clear_circuit_breaker(halted, "risk-officer-1", is_human=True, reason="reviewed", now=now)
    assert not cleared.active
