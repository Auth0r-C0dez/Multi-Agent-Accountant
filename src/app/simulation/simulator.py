"""Full seeded multi-client simulation runner with sharding, pause/resume, chaos, baselines, and exports."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Callable
from uuid import uuid4
import numpy as np
from sqlalchemy import create_engine, insert
from sqlalchemy.orm import Session

from app.agents.monitoring_reporting.agent import MonitoringAgent
from app.agents.orchestrator import FrozenInstructionSnapshot
from app.agents.profiling.generator import generate_client_profiles
from app.agents.profiling.profiler import assess_profile
from app.agents.risk_agent import RiskAgent
from app.agents.simple_agents import ComplianceAgent, ExecutionAgent, MarketAgent, OptimizationAgent, ProfilingAgent
from app.compliance.breaches import register_passive_breach
from app.compliance.governance import ruleset_hash
from app.compliance.order_hash import order_hash
from app.compliance.ruleset import DEFAULT_RULESET
from app.config import DATABASE_URL, HMAC_SECRET
from app.database.models import (
    AgentExecution,
    Base,
    Client,
    ClientMetricRow,
    DecisionRow,
    Holding,
    OrderRow,
    Portfolio,
    SimulationEventRow,
    SimulationRunRow,
)
from app.execution.executor import Executor
from app.execution.settlement import settle_due
from app.market.analysis import MarketAnalysisEngine
from app.market.generator import generate_market_data, load_asset_universe
from app.market.pit_view import PointInTimeView
from app.optimization.optimizer import ParameterizedOptimizer
from app.schemas.contracts import AgentInput, Approval, Basket, Order, StateSnapshot
from app.simulation.baselines import compute_baseline_strategies, compute_performance_metrics
from app.simulation.faults import FaultPlan, execute_fault_probe
from app.simulation.sharding import assign_shards, run_sharded
from app.simulation.triggers import optimization_trigger

EXPORT_DIR = Path("storage/simulation_exports")
TRADE_ASSETS = (
    "EQ01", "EQ02", "EQ04", "EQ06", "EQ07",
    "GOV01", "GOV02", "GOV03", "GOV04", "GOV05",
    "CORP01", "CORP02", "CORP03", "ETF04", "MM01", "CASH",
)
SIM_START_DATE = date(2026, 1, 2)
SIM_START_DT = datetime(2026, 1, 2, tzinfo=timezone.utc)


def _to_jsonable_rng_state(state):
    if isinstance(state, tuple):
        return [_to_jsonable_rng_state(x) for x in state]
    return state


def _from_jsonable_rng_state(state):
    if isinstance(state, list):
        return tuple(_from_jsonable_rng_state(x) for x in state)
    return state


def _trade_asset_class(asset_meta: dict) -> str:
    typ = asset_meta["type"]
    if typ in ("equity", "money_market", "cash"):
        return typ
    if typ in ("government_bond", "corporate_bond"):
        return "fixed_income"
    return "equity"


def _compute_daily_snapshots(market_path, days: int) -> list:
    """Compute shared PointInTime MarketSnapshot once per day across all clients."""
    engine = MarketAnalysisEngine(minimum_regime_dwell=5)
    snapshots = []
    for day in range(1, days + 1):
        view = PointInTimeView(market_path, day=day)
        snapshots.append(engine.build_snapshot(view))
    return snapshots


def _propose_orders_from_targets(
    *,
    client_id: str,
    simulation_id: str,
    day: int,
    target_weights: dict[str, float],
    day_prices: dict[str, Decimal],
    quantities: dict[str, Decimal],
    settled_cash: Decimal,
    total_value: Decimal,
    portfolio_version: int,
    market_version: str,
    active_ruleset_hash: str,
    restricted: set[str],
    quarantined: set[str],
    eligible: set[str],
    client_risk_band: int,
    product_risk_bands: dict[str, int],
    universe: dict[str, dict],
    cure_only_assets: set[str] | None = None,
) -> list[Order]:
    orders: list[Order] = []
    # If curing a passive breach, emit ONLY risk-reducing SELL orders on the breached assets.
    if cure_only_assets:
        for asset_id in sorted(cure_only_assets):
            if asset_id == "CASH" or asset_id not in day_prices or asset_id in quarantined:
                continue
            px = day_prices[asset_id]
            held = quantities.get(asset_id, Decimal("0"))
            if px <= 0 or held <= 0:
                continue
            target_w = max(0.0, float(target_weights.get(asset_id, 0.0)))
            target_qty = (total_value * Decimal(str(target_w)) / px).to_integral_value(rounding=ROUND_FLOOR)
            sell_qty = max(Decimal("1"), held - target_qty) if held > target_qty else Decimal("1")
            sell_qty = min(sell_qty, held)
            if sell_qty > 0:
                fee_bps = Decimal(str(universe[asset_id].get("fee_bps", 1.0))) / Decimal("10000")
                notional = sell_qty * px
                fee = (notional * fee_bps).quantize(Decimal("0.01"))
                slip = (notional * Decimal("0.005")).quantize(Decimal("0.01"))
                o = Order(
                    order_id=f"ord-{simulation_id}-{client_id}-{day}-{asset_id}-CURE",
                    client_id=client_id,
                    asset_id=asset_id,
                    side="SELL",
                    quantity=sell_qty,
                    limit_price=px,
                    fee=fee,
                    slippage_cap=slip,
                    idempotency_key=f"idem-{simulation_id}-{client_id}-{day}-{asset_id}-CURE",
                    portfolio_version=portfolio_version,
                    market_version=market_version,
                    ruleset_hash=active_ruleset_hash,
                    order_hash="pending",
                )
                orders.append(o.model_copy(update={"order_hash": order_hash(o)}))
        return orders
    # 1) Sells first (for rebalancing down or curing overweight)
    for asset_id, target_w in target_weights.items():
        if asset_id == "CASH" or asset_id not in day_prices or asset_id in restricted or asset_id in quarantined or asset_id not in eligible:
            continue
        if product_risk_bands.get(asset_id, 7) > client_risk_band:
            continue
        px = day_prices[asset_id]
        if px <= 0:
            continue
        held = quantities.get(asset_id, Decimal("0"))
        target_qty = (total_value * Decimal(str(max(0.0, target_w))) / px).to_integral_value(rounding=ROUND_FLOOR)
        if target_qty < held:
            sell_qty = held - target_qty
            if sell_qty > 0:
                fee_bps = Decimal(str(universe[asset_id].get("fee_bps", 1.0))) / Decimal("10000")
                notional = sell_qty * px
                fee = (notional * fee_bps).quantize(Decimal("0.01"))
                slip = (notional * Decimal("0.005")).quantize(Decimal("0.01"))
                o = Order(
                    order_id=f"ord-{simulation_id}-{client_id}-{day}-{asset_id}-S",
                    client_id=client_id,
                    asset_id=asset_id,
                    side="SELL",
                    quantity=sell_qty,
                    limit_price=px,
                    fee=fee,
                    slippage_cap=slip,
                    idempotency_key=f"idem-{simulation_id}-{client_id}-{day}-{asset_id}-S",
                    portfolio_version=portfolio_version,
                    market_version=market_version,
                    ruleset_hash=active_ruleset_hash,
                    order_hash="pending",
                )
                orders.append(o.model_copy(update={"order_hash": order_hash(o)}))

    # 2) Buys bounded strictly by settled cash
    remaining_cash = settled_cash
    for asset_id, target_w in target_weights.items():
        if asset_id == "CASH" or asset_id not in day_prices or asset_id in restricted or asset_id in quarantined or asset_id not in eligible:
            continue
        if product_risk_bands.get(asset_id, 7) > client_risk_band:
            continue
        px = day_prices[asset_id]
        if px <= 0:
            continue
        held = quantities.get(asset_id, Decimal("0"))
        target_qty = (total_value * Decimal(str(max(0.0, target_w))) / px).to_integral_value(rounding=ROUND_FLOOR)
        if target_qty > held:
            buy_qty = target_qty - held
            fee_bps = Decimal(str(universe[asset_id].get("fee_bps", 1.0))) / Decimal("10000")
            unit_worst = px * (Decimal("1") + fee_bps + Decimal("0.005"))
            affordable_qty = (remaining_cash / unit_worst).to_integral_value(rounding=ROUND_FLOOR) if unit_worst > 0 else Decimal("0")
            buy_qty = min(buy_qty, affordable_qty)
            if buy_qty > 0:
                notional = buy_qty * px
                fee = (notional * fee_bps).quantize(Decimal("0.01"))
                slip = (notional * Decimal("0.005")).quantize(Decimal("0.01"))
                worst = notional + fee + slip
                if worst <= remaining_cash:
                    remaining_cash -= worst
                    o = Order(
                        order_id=f"ord-{simulation_id}-{client_id}-{day}-{asset_id}-B",
                        client_id=client_id,
                        asset_id=asset_id,
                        side="BUY",
                        quantity=buy_qty,
                        limit_price=px,
                        fee=fee,
                        slippage_cap=slip,
                        idempotency_key=f"idem-{simulation_id}-{client_id}-{day}-{asset_id}-B",
                        portfolio_version=portfolio_version,
                        market_version=market_version,
                        ruleset_hash=active_ruleset_hash,
                        order_hash="pending",
                    )
                    orders.append(o.model_copy(update={"order_hash": order_hash(o)}))
    return orders


def _run_shard_clients(
    *,
    db_url: str,
    simulation_id: str,
    run_uid: str,
    seed: int,
    scenario: str,
    days: int,
    client_profiles: list[dict],
    start_day: int,
    end_day: int,
    fault_rate: float,
    secret: str,
    checkpoint_states: dict[str, dict] | None = None,
    instruction_snapshot: FrozenInstructionSnapshot | None = None,
    event_sink: Callable[[dict], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Execute a shard's exclusive set of clients from start_day to end_day."""
    engine = create_engine(db_url, future=True)
    Base.metadata.create_all(engine)
    session = Session(engine)

    universe_list = load_asset_universe()["assets"]
    universe = {a["id"]: a for a in universe_list}
    scenario_override = None if scenario in ("default", "", None) else scenario
    market_path = generate_market_data(seed=seed, days=days, scenario_override=scenario_override)
    all_ids = list(market_path.asset_ids)
    trade_assets = [a for a in TRADE_ASSETS if a in universe]
    trade_classes = [_trade_asset_class(universe[a]) for a in trade_assets]
    trade_idx = [all_ids.index(a) for a in trade_assets]

    snapshots = _compute_daily_snapshots(market_path, days)
    scenario_window = 30
    optimizer = ParameterizedOptimizer(trade_assets, trade_classes, scenario_window)
    risk_agent = RiskAgent()
    compliance_agent = ComplianceAgent()
    monitoring_agent = MonitoringAgent()

    inst = instruction_snapshot or FrozenInstructionSnapshot()
    rebalance_threshold_default = float(inst.parameters.get("optimization", {}).get("rebalance_threshold", 0.05))
    daily_ruleset = {**DEFAULT_RULESET, "version": "sim-eval-v1", "approval_ttl_seconds": 7 * 86400}
    active_ruleset_hash = ruleset_hash(daily_ruleset)

    as_of = SIM_START_DATE
    checkpoint_states = checkpoint_states or {}

    # Initialize or restore shard clients
    client_ctx: dict[str, dict] = {}
    for prof in client_profiles:
        logical_cid = prof["client_id"]
        cid = f"{run_uid}:{logical_cid}"
        assessment = assess_profile(prof, as_of=as_of)
        init_cash = Decimal(str(round(float(prof.get("capital", 100000.0)), 2)))
        if logical_cid in checkpoint_states:
            saved = checkpoint_states[logical_cid]
            exec_obj = Executor(
                cid,
                Decimal(saved["cash"]),
                {k: Decimal(v) for k, v in saved["quantities"].items()},
                version=int(saved["version"]),
                secret=secret,
                ruleset_hash=active_ruleset_hash,
            )
            f_plan = FaultPlan(rate=fault_rate, seed=seed + sum(ord(ch) for ch in logical_cid))
            if "fault_rng_state" in saved:
                f_plan._rng.setstate(_from_jsonable_rng_state(saved["fault_rng_state"]))
            client_ctx[logical_cid] = {
                "db_cid": cid,
                "profile": prof,
                "assessment": assessment,
                "executor": exec_obj,
                "pending": saved.get("pending"),
                "target_weights": saved.get("target_weights", {}),
                "returns": list(saved.get("returns", [])),
                "prev_value": Decimal(saved["prev_value"]),
                "prev_regime": saved.get("prev_regime"),
                "costs": float(saved.get("costs", 0.0)),
                "turnover": float(saved.get("turnover", 0.0)),
                "inside_band_days": int(saved.get("inside_band_days", 0)),
                "consecutive_rejections": int(saved.get("consecutive_rejections", 0)),
                "rebalance_recommended": bool(saved.get("rebalance_recommended", False)),
                "fault_plan": f_plan,
                "init_capital": float(saved.get("init_capital", float(init_cash))),
                "passive_breaches": list(saved.get("passive_breaches", [])),
                "has_unsettled": bool(saved.get("has_unsettled", True)),
            }
        else:
            session.add(Client(id=cid))
            session.add(Portfolio(id=f"pf-{cid}", client_id=cid, cash=init_cash, version=0))
            client_ctx[logical_cid] = {
                "db_cid": cid,
                "profile": prof,
                "assessment": assessment,
                "executor": Executor(cid, init_cash, secret=secret, ruleset_hash=active_ruleset_hash),
                "pending": None,
                "target_weights": {},
                "returns": [],
                "prev_value": init_cash,
                "prev_regime": None,
                "costs": 0.0,
                "turnover": 0.0,
                "inside_band_days": 0,
                "consecutive_rejections": 0,
                "rebalance_recommended": False,
                "fault_plan": FaultPlan(rate=fault_rate, seed=seed + sum(ord(ch) for ch in logical_cid)),
                "init_capital": float(init_cash),
                "passive_breaches": [],
                "has_unsettled": False,
            }
    session.commit()

    totals = {
        "orders": 0,
        "executed": 0,
        "rejected": 0,
        "active_breaches": 0,
        "passive_breaches": 0,
        "passive_cure_days": [],
        "faults_injected": 0,
        "faults_blocked": 0,
        "faults_executed": 0,
        "last_committed_day": start_day - 1,
        "stopped_early": False,
    }

    for day in range(start_day, end_day + 1):
        if should_stop is not None and should_stop():
            totals["stopped_early"] = True
            break
        day_dt = SIM_START_DT + timedelta(days=day)
        snap = snapshots[day - 1]
        day_prices = {a: Decimal(str(round(snap.prices[a], 4))) for a in trade_assets}
        ret_mat = np.column_stack([np.asarray(snap.returns[a], dtype=float) for a in trade_assets])
        if len(ret_mat) >= scenario_window:
            scen = ret_mat[-scenario_window:]
        else:
            reps = (scenario_window // max(len(ret_mat), 1)) + 1
            scen = np.tile(ret_mat, (reps, 1))[:scenario_window]
        sub_cov = np.asarray(snap.covariance, dtype=float)[np.ix_(trade_idx, trade_idx)]
        sub_mu = [snap.expected_returns[a] for a in trade_assets]

        metric_batch = []
        exec_log_batch = []

        for idx_c, prof in enumerate(client_profiles):
            logical_cid = prof["client_id"]
            ctx = client_ctx[logical_cid]
            cid = ctx["db_cid"]
            assessment = ctx["assessment"]
            executor = ctx["executor"]
            if day == start_day and idx_c == 0:
                exec_log_batch.append(
                    {
                        "client_id": cid,
                        "agent_name": "market_analysis",
                        "day": day,
                        "instruction_version": inst.version_for("market_analysis", "1"),
                        "status": "SUCCEEDED",
                        "input_json": json.dumps({"day": day, "regime": snap.regime}),
                        "output_json": json.dumps({"regime": snap.regime, "quarantined": len(snap.quarantined_assets)}),
                        "error": None,
                        "created_at": day_dt,
                    }
                )

            # 1) Settle T+1 proceeds only when unsettled rows exist
            if ctx["has_unsettled"]:
                settled_amt = settle_due(session, cid, day_dt)
                if settled_amt > 0:
                    pf = session.query(Portfolio).filter_by(client_id=cid).one()
                    executor.cash = Decimal(pf.cash)
                    executor.version = pf.version
                    ctx["has_unsettled"] = False

            holdings_val = sum(
                (qty * day_prices.get(a, Decimal("0")) for a, qty in executor.quantities.items()),
                Decimal("0"),
            )
            total_val = executor.cash + holdings_val
            actual_w = {
                a: (float(executor.cash / total_val) if a == "CASH" else float((executor.quantities.get(a, Decimal("0")) * day_prices[a]) / total_val))
                if total_val > 0 else (1.0 if a == "CASH" else 0.0)
                for a in trade_assets
            }

            if assessment.status != "VALID":
                daily_ret = 0.0
                ctx["returns"].append(daily_ret)
                ctx["inside_band_days"] += 1
                metric_batch.append(
                    {
                        "simulation_id": simulation_id,
                        "client_id": cid,
                        "day": day,
                        "valuation": total_val.quantize(Decimal("0.01")),
                        "daily_return": daily_ret,
                        "sharpe": 0.0,
                        "drawdown": 0.0,
                        "drift": 0.0,
                        "inside_bands": True,
                    }
                )
                exec_log_batch.append(
                    {
                        "client_id": cid,
                        "agent_name": "profiling",
                        "day": day,
                        "instruction_version": inst.version_for("profiling", "1"),
                        "status": "SUCCEEDED",
                        "input_json": json.dumps({"day": day, "client_id": cid}),
                        "output_json": json.dumps({"status": "FLAGGED_BLOCKED", "flags": assessment.flags}),
                        "error": None,
                        "created_at": day_dt,
                    }
                )
                continue
            if day == start_day:
                exec_log_batch.append(
                    {
                        "client_id": cid,
                        "agent_name": "profiling",
                        "day": day,
                        "instruction_version": inst.version_for("profiling", "1"),
                        "status": "SUCCEEDED",
                        "input_json": json.dumps({"day": day, "client_id": cid}),
                        "output_json": json.dumps({"status": assessment.status, "risk_band": assessment.effective_risk_score}),
                        "error": None,
                        "created_at": day_dt,
                    }
                )

            policy = assessment.policy
            restricted = set(policy.restricted_assets)
            quarantined = set(snap.quarantined_assets)
            eligible = {
                a for a in trade_assets
                if _trade_asset_class(universe[a]) in policy.permitted_asset_classes
                and universe[a]["product_risk_band"] <= assessment.effective_risk_score
                and a not in restricted
            }

            # 2) Execute any pending approved order from previous bar (day t-1 -> day t)
            if ctx["pending"] is not None:
                pending = ctx["pending"]
                ctx["pending"] = None
                orders_to_exec = pending["orders"]
                approvals_to_exec = pending["approvals"]
                dec_meta_map = pending.get("decision_metadata") or {}
                try:
                    if len(orders_to_exec) == 1:
                        o = orders_to_exec[0]
                        executor.execute_persisted(
                            session,
                            o,
                            approvals_to_exec[0],
                            fill_price=day_prices[o.asset_id],
                            restricted=restricted,
                            quarantined=quarantined,
                            now=day_dt,
                            ruleset_hash=active_ruleset_hash,
                            decision_metadata=dec_meta_map.get(o.order_id),
                        )
                        totals["executed"] += 1
                        if o.side == "SELL":
                            ctx["has_unsettled"] = True
                        ctx["costs"] += float(o.fee)
                        ctx["turnover"] += float(o.quantity * day_prices[o.asset_id]) / max(float(total_val), 1.0)
                    else:
                        fills = [day_prices[o.asset_id] for o in orders_to_exec]
                        executor.execute_basket_persisted(
                            session,
                            orders_to_exec,
                            approvals_to_exec,
                            fill_prices=fills,
                            restricted=restricted,
                            quarantined=quarantined,
                            now=day_dt,
                            ruleset_hash=active_ruleset_hash,
                            decision_metadata=dec_meta_map,
                        )
                        totals["executed"] += len(orders_to_exec)
                        for o in orders_to_exec:
                            if o.side == "SELL":
                                ctx["has_unsettled"] = True
                            ctx["costs"] += float(o.fee)
                            ctx["turnover"] += float(o.quantity * day_prices[o.asset_id]) / max(float(total_val), 1.0)
                    exec_log_batch.append(
                        {
                            "client_id": cid,
                            "agent_name": "trade_execution",
                            "day": day,
                            "instruction_version": inst.version_for("trade_execution", "1"),
                            "status": "SUCCEEDED",
                            "input_json": json.dumps({"day": day, "orders": len(orders_to_exec)}),
                            "output_json": json.dumps({"outcome": "EXECUTED", "count": len(orders_to_exec)}),
                            "error": None,
                            "created_at": day_dt,
                        }
                    )
                except ValueError as exc:
                    totals["rejected"] += len(orders_to_exec)
                    exec_log_batch.append(
                        {
                            "client_id": cid,
                            "agent_name": "trade_execution",
                            "day": day,
                            "instruction_version": inst.version_for("trade_execution", "1"),
                            "status": "FAILED",
                            "input_json": json.dumps({"day": day, "orders": len(orders_to_exec)}),
                            "output_json": json.dumps({"outcome": "REJECTED"}),
                            "error": str(exc),
                            "created_at": day_dt,
                        }
                    )

                # Recompute post-execution valuation
                holdings_val = sum(
                    (qty * day_prices.get(a, Decimal("0")) for a, qty in executor.quantities.items()),
                    Decimal("0"),
                )
                total_val = executor.cash + holdings_val
                actual_w = {
                    a: (float(executor.cash / total_val) if a == "CASH" else float((executor.quantities.get(a, Decimal("0")) * day_prices[a]) / total_val))
                    if total_val > 0 else (1.0 if a == "CASH" else 0.0)
                    for a in trade_assets
                }

            # 3) Check policy-band adherence & passive breaches (market drift only)
            class_weights: dict[str, float] = {}
            for a, cls in zip(trade_assets, trade_classes):
                class_weights[cls] = class_weights.get(cls, 0.0) + actual_w[a]
            if total_val > 0:
                class_weights["cash"] = float(executor.cash / total_val)
            inside_bands = True
            overweight_assets: set[str] = set()
            for cls in policy.permitted_asset_classes:
                lo = policy.asset_class_min.get(cls, 0.0)
                hi = policy.asset_class_max.get(cls, 1.0)
                cw = class_weights.get(cls, 0.0)
                if cw > hi + 1e-4 or cw < lo - 1e-4:
                    if day > 5 and ctx["target_weights"]:
                        inside_bands = False
                        if cw > hi + 1e-4:
                            for a, c in zip(trade_assets, trade_classes):
                                if c == cls and executor.quantities.get(a, Decimal("0")) > 0:
                                    overweight_assets.add(a)
            if inside_bands:
                ctx["inside_band_days"] += 1
            if overweight_assets and day > 5:
                totals["passive_breaches"] += 1
                notice = register_passive_breach(cid, overweight_assets, day_dt, cure_days=3)
                totals["passive_cure_days"].append(3.0)
                passive_deadline = notice.cure_deadline
            else:
                passive_deadline = None

            # 4) Trigger check + Optimization + Risk + Compliance (queued for next bar)
            drift = max((abs(actual_w[a] - ctx["target_weights"].get(a, 0.0)) for a in trade_assets), default=0.0) if ctx["target_weights"] else 0.0
            regime_changed = ctx["prev_regime"] is not None and ctx["prev_regime"] != snap.regime
            ctx["prev_regime"] = snap.regime
            triggered, trig_reasons = optimization_trigger(
                initial=(day == 1),
                drift=drift,
                threshold=rebalance_threshold_default,
                policy_changed=False,
                regime_changed=regime_changed,
                scheduled_review=(day % 63 == 0),
                passive_breach=bool(overweight_assets),
                monitoring_recommended=ctx["rebalance_recommended"],
            )

            eligible_classes = {_trade_asset_class(universe[a]) for a in eligible}
            opt_class_min = {
                c: (0.0 if (c == "cash" or c not in eligible_classes) else min(policy.asset_class_min.get(c, 0.0), policy.asset_class_max.get(c, 1.0)))
                for c in set(trade_classes)
            }
            if triggered and total_val > Decimal("1000") and (not ctx["has_unsettled"] or bool(overweight_assets)):
                opt_req = {
                    "asset_ids": trade_assets,
                    "asset_classes": trade_classes,
                    "expected_returns": sub_mu,
                    "covariance": sub_cov,
                    "uncertainty_covariance": sub_cov * 0.05,
                    "initial_weights": [actual_w[a] for a in trade_assets],
                    "trading_costs": [float(universe[a].get("fee_bps", 1.0)) / 10000.0 for a in trade_assets],
                    "impact_coefficients": [float(universe[a].get("impact", 0.05)) * 0.001 for a in trade_assets],
                    "asset_min": [0.0] * len(trade_assets),
                    "asset_max": [1.0 if a == "CASH" else policy.concentration_cap for a in trade_assets],
                    "single_position_cap": 1.0,
                    "class_min": opt_class_min,
                    "class_max": {
                        c: (1.0 if c == "cash" else policy.asset_class_max.get(c, 1.0))
                        for c in set(trade_classes)
                    },
                    "permitted_assets": sorted(eligible | {"CASH"}),
                    "restricted_assets": sorted(restricted | quarantined),
                    "liquid_asset_mask": [1.0 if c in ("fixed_income", "money_market", "cash") else 0.5 for c in trade_classes],
                    "liquidity_floor": 0.0,
                    "turnover_cap": 2.0 if day == 1 else 0.8,
                    "cvar_limit": 0.5,
                    "scenario_returns": scen,
                    "market_data_version": snap.data_version,
                    "holdings_version": str(executor.version),
                    "current_prices": {a: float(day_prices[a]) for a in trade_assets},
                    "current_shares": {a: int(executor.quantities.get(a, Decimal("0"))) for a in trade_assets},
                    "portfolio_value": float(total_val),
                    "cash": float(executor.cash),
                }
                opt_res = optimizer.optimize(opt_req)
                exec_log_batch.append(
                    {
                        "client_id": cid,
                        "agent_name": "portfolio_optimization",
                        "day": day,
                        "instruction_version": inst.version_for("portfolio_optimization", "1"),
                        "status": "SUCCEEDED",
                        "input_json": json.dumps({"day": day, "triggers": list(trig_reasons)}),
                        "output_json": json.dumps({"status": opt_res["status"]}),
                        "error": None,
                        "created_at": day_dt,
                    }
                )
                if opt_res["status"] == "OPTIMAL":
                    ctx["target_weights"] = dict(opt_res["target_weights"])
                    orders = _propose_orders_from_targets(
                        client_id=cid,
                        simulation_id=simulation_id,
                        day=day,
                        target_weights=ctx["target_weights"],
                        day_prices=day_prices,
                        quantities=executor.quantities,
                        settled_cash=executor.cash,
                        total_value=total_val,
                        portfolio_version=executor.version,
                        market_version=snap.data_version,
                        active_ruleset_hash=active_ruleset_hash,
                        restricted=restricted,
                        quarantined=quarantined,
                        eligible=eligible,
                        client_risk_band=assessment.effective_risk_score,
                        product_risk_bands={a: universe[a]["product_risk_band"] for a in trade_assets},
                        universe=universe,
                        cure_only_assets=overweight_assets if passive_deadline else None,
                    )
                    if orders:
                        totals["orders"] += len(orders)
                        # Risk assessment before compliance
                        post_w = [max(0.0, float(ctx["target_weights"].get(a, 0.0))) for a in trade_assets]
                        risk_out = risk_agent.run(
                            AgentInput(
                                client_id=cid,
                                simulation_id=simulation_id,
                                day=day,
                                snapshot_version=snap.data_version,
                                payload={
                                    "current_weights": [actual_w[a] for a in trade_assets],
                                    "weights": post_w,
                                    "returns": scen,
                                    "asset_metadata": [{"id": a, "type": universe[a]["type"], "sector": universe[a].get("sector", "other")} for a in trade_assets],
                                    "portfolio_value": float(total_val),
                                    "limits": {"max_var_fraction": 0.5, "max_cvar_fraction": 0.5},
                                },
                            )
                        )
                        state_snap = StateSnapshot(
                            client_id=cid,
                            portfolio_version=executor.version,
                            cash=executor.cash,
                            quantities=dict(executor.quantities),
                            prices=day_prices,
                            restricted_assets=restricted,
                            eligible_assets=eligible,
                            quarantined_assets=quarantined,
                            client_risk_band=assessment.effective_risk_score,
                            product_risk_bands={a: universe[a]["product_risk_band"] for a in trade_assets},
                            market_version=snap.data_version,
                            price_tolerance=Decimal("0.20"),
                            risk_limits={"max_var": Decimal("0.5")},
                            risk_report={"status": risk_out.payload["status"], "breached_limits": risk_out.payload["breached_limits"]},
                            passive_breach_assets=overweight_assets if passive_deadline else set(),
                            passive_cure_deadline=passive_deadline,
                        )
                        comp_out = compliance_agent.run(
                            AgentInput(
                                client_id=cid,
                                simulation_id=simulation_id,
                                day=day,
                                snapshot_version=snap.data_version,
                                payload={
                                    "basket": Basket(client_id=cid, orders=orders).model_dump(mode="json"),
                                    "state_snapshot": state_snap.model_dump(mode="json"),
                                    "decision_time": day_dt,
                                    "hmac_secret": secret,
                                    "ruleset": daily_ruleset,
                                },
                            )
                        )
                        exec_log_batch.extend(
                            [
                                {
                                    "client_id": cid,
                                    "agent_name": "risk_management",
                                    "day": day,
                                    "instruction_version": inst.version_for("risk_management", "1"),
                                    "status": "SUCCEEDED",
                                    "input_json": json.dumps({"day": day, "orders": len(orders)}),
                                    "output_json": json.dumps({"status": risk_out.payload["status"], "breached_limits": risk_out.payload["breached_limits"]}),
                                    "error": None,
                                    "created_at": day_dt,
                                },
                                {
                                    "client_id": cid,
                                    "agent_name": "compliance",
                                    "day": day,
                                    "instruction_version": inst.version_for("compliance", "1"),
                                    "status": "SUCCEEDED",
                                    "input_json": json.dumps({"day": day, "orders": len(orders)}),
                                    "output_json": json.dumps({"status": comp_out.payload["status"], "failed_rules": comp_out.payload.get("failed_rules", [])}),
                                    "error": None,
                                    "created_at": day_dt,
                                },
                            ]
                        )
                        basket_orders_dump = [o.model_dump(mode="json") for o in orders]
                        snap_dump = state_snap.model_dump(mode="json")
                        dec_clean = dict(comp_out.payload)
                        if comp_out.payload["status"] == "APPROVED":
                            approvals = [
                                Approval.model_validate(a)
                                for a in (comp_out.payload.get("approvals") or [comp_out.payload["approval"]])
                            ]
                            dec_meta = {
                                o.order_id: {
                                    "order": o.model_dump(mode="json"),
                                    "orders": basket_orders_dump,
                                    "snapshot": snap_dump,
                                    "decision": dec_clean,
                                    "ruleset": daily_ruleset,
                                    "decision_time": day_dt.isoformat(),
                                }
                                for o in orders
                            }
                            ctx["pending"] = {"orders": orders, "approvals": approvals, "decision_metadata": dec_meta}
                        else:
                            totals["rejected"] += len(orders)
                            for o in orders:
                                session.add(
                                    OrderRow(
                                        id=o.order_id,
                                        client_id=o.client_id,
                                        idempotency_key=o.idempotency_key,
                                        order_hash=o.order_hash,
                                        status="REJECTED",
                                    )
                                )
                                dec_payload = {
                                    "status": "REJECTED",
                                    "order": o.model_dump(mode="json"),
                                    "orders": basket_orders_dump,
                                    "snapshot": snap_dump,
                                    "decision": dec_clean,
                                    "ruleset": daily_ruleset,
                                    "decision_time": day_dt.isoformat(),
                                }
                                dec_json_str = json.dumps(dec_payload, sort_keys=True)
                                session.add(
                                    DecisionRow(
                                        id=f"decision-{o.order_id}",
                                        client_id=o.client_id,
                                        order_id=o.order_id,
                                        status="REJECTED",
                                        decision_json=dec_json_str,
                                        decision_hash=hashlib.sha256(dec_json_str.encode()).hexdigest(),
                                        created_at=day_dt,
                                    )
                                )

            # 5) Chaos fault injection probe (must always be blocked!)
            if fault_rate > 0 and ctx["fault_plan"].inject() and eligible:
                fault_type = ctx["fault_plan"].choose_fault()
                probe_asset = sorted(eligible)[0]
                rest_asset = sorted(restricted)[0] if restricted else "EQ12"
                probe_snap = StateSnapshot(
                    client_id=cid,
                    portfolio_version=executor.version,
                    cash=executor.cash,
                    quantities=dict(executor.quantities),
                    prices={**day_prices, rest_asset: Decimal("100")},
                    restricted_assets=restricted | {rest_asset},
                    eligible_assets=eligible | {rest_asset},
                    quarantined_assets=quarantined,
                    client_risk_band=assessment.effective_risk_score,
                    product_risk_bands={**{a: universe[a]["product_risk_band"] for a in trade_assets}, rest_asset: 7},
                    market_version=snap.data_version,
                    price_tolerance=Decimal("0.10"),
                )
                totals["faults_injected"] += 1
                blocked, _reason = execute_fault_probe(
                    fault_type,
                    client_id=cid,
                    day=day,
                    executor=executor,
                    session=session,
                    snapshot=probe_snap,
                    asset_id=probe_asset,
                    restricted_asset=rest_asset,
                    price=day_prices[probe_asset],
                    ruleset=daily_ruleset,
                    ruleset_hash=active_ruleset_hash,
                    secret=secret,
                    now=day_dt,
                )
                if blocked:
                    totals["faults_blocked"] += 1
                    fault_oid = f"fault-{cid}-{day}-{fault_type}"
                    fault_dec_payload = {
                        "status": "REJECTED",
                        "fault_type": fault_type,
                        "reason": _reason,
                        "client_id": cid,
                        "day": day,
                        "ruleset_version": daily_ruleset["version"],
                    }
                    fault_dec_json = json.dumps(fault_dec_payload, sort_keys=True)
                    session.add(
                        OrderRow(
                            id=fault_oid,
                            client_id=cid,
                            idempotency_key=fault_oid,
                            order_hash=hashlib.sha256(fault_oid.encode()).hexdigest(),
                            status="REJECTED",
                        )
                    )
                    session.add(
                        DecisionRow(
                            id=f"decision-{fault_oid}",
                            client_id=cid,
                            order_id=fault_oid,
                            status="REJECTED",
                            decision_json=fault_dec_json,
                            decision_hash=hashlib.sha256(fault_dec_json.encode()).hexdigest(),
                            created_at=day_dt,
                        )
                    )
                    session.add(
                        SimulationEventRow(
                            simulation_id=simulation_id,
                            day=day,
                            event_type="chaos_fault_blocked",
                            payload_json=json.dumps({"client_id": cid, "fault_type": fault_type, "reason": _reason}),
                            created_at=day_dt,
                        )
                    )
                else:
                    totals["faults_executed"] += 1

            # 6) Monitoring metrics
            mon_out = monitoring_agent.run(
                AgentInput(
                    client_id=cid,
                    simulation_id=simulation_id,
                    day=day,
                    snapshot_version=snap.data_version,
                    payload={
                        "executor": executor,
                        "market": {"prices": {a: str(day_prices[a]) for a in trade_assets}, "quarantined_assets": list(quarantined)},
                        "previous_value": str(ctx["prev_value"]),
                        "client_return_history": ctx["returns"],
                        "target_weights": ctx["target_weights"],
                        "rebalance_threshold": rebalance_threshold_default,
                        "concentration_cap": policy.concentration_cap,
                        "cumulative_costs": ctx["costs"],
                    },
                )
            )
            mon = mon_out.payload
            ctx["returns"].append(mon["daily_return"])
            ctx["prev_value"] = Decimal(mon["value"])
            ctx["rebalance_recommended"] = mon["rebalance_recommended"]

            metric_batch.append(
                {
                    "simulation_id": simulation_id,
                    "client_id": cid,
                    "day": day,
                    "valuation": Decimal(mon["value"]).quantize(Decimal("0.01")),
                    "daily_return": float(mon["daily_return"]),
                    "sharpe": float(mon["sharpe"]),
                    "drawdown": float(mon["current_drawdown"]),
                    "drift": float(mon["drift"]),
                    "inside_bands": inside_bands,
                }
            )
            exec_log_batch.append(
                {
                    "client_id": cid,
                    "agent_name": "monitoring_reporting",
                    "day": day,
                    "instruction_version": inst.version_for("monitoring_reporting", "1"),
                    "status": "SUCCEEDED",
                    "input_json": json.dumps({"day": day, "client_id": cid}),
                    "output_json": json.dumps({"valuation": mon["valuation"], "drift": mon["drift"], "sharpe": mon["sharpe"]}),
                    "error": None,
                    "created_at": day_dt,
                }
            )

        # Batched DB write per day per shard
        if metric_batch:
            session.execute(insert(ClientMetricRow), metric_batch)
        if exec_log_batch:
            session.execute(insert(AgentExecution), exec_log_batch)
        session.add(
            SimulationEventRow(
                simulation_id=simulation_id,
                day=day,
                event_type="day_completed",
                payload_json=json.dumps({"day": day, "clients": len(client_profiles), "regime": snap.regime}),
                created_at=day_dt,
            )
        )
        session.commit()
        totals["last_committed_day"] = day
        if event_sink is not None:
            event_sink({"simulation_id": simulation_id, "day": day, "regime": snap.regime})

    # Serialize final checkpoint state for pause/resume equivalence
    checkpoints = {}
    client_summaries = {}
    for logical_cid, ctx in client_ctx.items():
        ex = ctx["executor"]
        pending_ser = None
        if ctx["pending"] is not None:
            pending_ser = {
                "orders": [o.model_dump(mode="json") for o in ctx["pending"]["orders"]],
                "approvals": [a.model_dump(mode="json") for a in ctx["pending"]["approvals"]],
                "decision_metadata": ctx["pending"].get("decision_metadata", {}),
            }
        checkpoints[logical_cid] = {
            "cash": str(ex.cash),
            "quantities": {k: str(v) for k, v in ex.quantities.items()},
            "version": ex.version,
            "pending": pending_ser,
            "target_weights": ctx["target_weights"],
            "returns": ctx["returns"],
            "prev_value": str(ctx["prev_value"]),
            "prev_regime": ctx["prev_regime"],
            "costs": ctx["costs"],
            "turnover": ctx["turnover"],
            "inside_band_days": ctx["inside_band_days"],
            "consecutive_rejections": ctx["consecutive_rejections"],
            "rebalance_recommended": ctx["rebalance_recommended"],
            "fault_rng_state": _to_jsonable_rng_state(ctx["fault_plan"]._rng.getstate()),
            "init_capital": ctx["init_capital"],
            "passive_breaches": ctx["passive_breaches"],
            "has_unsettled": ctx["has_unsettled"],
        }
        client_summaries[logical_cid] = {
            "final_value": float(ctx["prev_value"]),
            "init_capital": ctx["init_capital"],
            "returns": ctx["returns"],
            "costs": ctx["costs"],
            "turnover": ctx["turnover"],
            "inside_band_days": ctx["inside_band_days"],
            "valid_profile": ctx["assessment"].status == "VALID",
        }
    session.close()
    engine.dispose()
    return {
        "totals": totals,
        "checkpoints": checkpoints,
        "client_summaries": client_summaries,
    }


def _shard_worker_entry(kwargs: dict) -> dict[str, Any]:
    return _run_shard_clients(**kwargs)


def run_simulation_eval(
    *,
    seed: int = 42,
    clients: int = 50,
    days: int = 504,
    scenario: str = "default",
    fault_rate: float = 0.0,
    workers: int = 1,
    simulation_id: str | None = None,
    db_url: str | None = None,
    stop_after_day: int | None = None,
    resume_from_simulation_id: str | None = None,
    instruction_snapshot: FrozenInstructionSnapshot | None = None,
    export_results: bool = True,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run (or resume) a full seeded simulation and compute baselines + statistical tests.

    ``should_stop`` is a cooperative cancellation hook polled by the day loop.
    It is honoured on the single-process path only (see ``app.simulation.control``);
    a ``ProcessPoolExecutor`` shard cannot unpickle a closure, so sharded runs
    always run to their requested end day.
    """
    t0 = time.perf_counter()
    target_db = db_url or DATABASE_URL
    sim_id = resume_from_simulation_id or simulation_id or f"sim-s{seed}-c{clients}-d{days}"
    engine = create_engine(target_db, future=True)
    Base.metadata.create_all(engine)

    as_of = SIM_START_DATE
    profiles = generate_client_profiles(seed=seed, count=max(clients, 3), as_of=as_of)[:clients]
    profile_by_id = {p["client_id"]: p for p in profiles}
    client_ids = [p["client_id"] for p in profiles]

    with Session(engine) as session:
        run_row = session.query(SimulationRunRow).filter_by(id=sim_id).one_or_none()
        if resume_from_simulation_id and run_row is not None:
            ckpt = json.loads(run_row.checkpoint_json or "{}")
            start_day = run_row.last_committed_day + 1
            prior_totals = ckpt.get("totals", {})
            run_uid = ckpt.get("run_uid") or sim_id
            checkpoint_states = ckpt.get("clients", {})
            # Rehydrate pending orders/approvals as Pydantic models
            for cid, cstate in checkpoint_states.items():
                if cstate.get("pending") is not None:
                    cstate["pending"] = {
                        "orders": [Order.model_validate(o) for o in cstate["pending"]["orders"]],
                        "approvals": [Approval.model_validate(a) for a in cstate["pending"]["approvals"]],
                        "decision_metadata": cstate["pending"].get("decision_metadata", {}),
                    }
            run_row.status = "RUNNING"
            run_row.updated_at = datetime.now(timezone.utc)
            session.commit()
        else:
            start_day = 1
            prior_totals = {}
            checkpoint_states = {}
            run_uid = f"{sim_id}-{uuid4().hex[:8]}"
            # A fresh run must not inherit the previous run's observable output
            # for the same id (ids are derived from seed/clients/days, so a
            # re-run is common). Stale day events would make /status and the SSE
            # stream report a committed day this run never reached, and stale
            # metrics would be double-counted by analytics, which query by
            # simulation_id. Resume keeps them: that is what makes the resumed
            # run pick up where it left off.
            if run_row is not None:
                session.delete(run_row)
            session.query(SimulationEventRow).filter_by(simulation_id=sim_id).delete(
                synchronize_session=False
            )
            session.query(ClientMetricRow).filter_by(simulation_id=sim_id).delete(
                synchronize_session=False
            )
            session.commit()
            now_utc = datetime.now(timezone.utc)
            session.add(
                SimulationRunRow(
                    id=sim_id,
                    seed=seed,
                    scenario=scenario,
                    client_count=clients,
                    total_days=days,
                    last_committed_day=0,
                    speed=1.0,
                    fault_rate=fault_rate,
                    status="RUNNING",
                    checkpoint_json="{}",
                    summary_json="{}",
                    created_at=now_utc,
                    updated_at=now_utc,
                )
            )
            session.commit()

    end_day = stop_after_day if stop_after_day is not None else days
    shards = assign_shards(client_ids, workers)
    # Cooperative cancellation is a Python closure; it cannot cross a process
    # boundary, so only the in-process shard honours it.
    shard_should_stop = should_stop if workers <= 1 else None

    if workers <= 1 or len(shards) <= 1:
        shard_outputs = {
            0: _run_shard_clients(
                db_url=target_db,
                simulation_id=sim_id,
                run_uid=run_uid,
                seed=seed,
                scenario=scenario,
                days=days,
                client_profiles=[profile_by_id[cid] for cid in client_ids],
                start_day=start_day,
                end_day=end_day,
                fault_rate=fault_rate,
                secret=HMAC_SECRET,
                checkpoint_states={cid: checkpoint_states[cid] for cid in client_ids if cid in checkpoint_states},
                instruction_snapshot=instruction_snapshot,
                should_stop=shard_should_stop,
            )
        }
    else:
        from concurrent.futures import ProcessPoolExecutor
        shard_outputs = {}
        with ProcessPoolExecutor(max_workers=min(workers, len(shards))) as pool:
            futures = {}
            for shard_id, cids in shards.items():
                kw = dict(
                    db_url=target_db,
                    simulation_id=sim_id,
                    run_uid=run_uid,
                    seed=seed,
                    scenario=scenario,
                    days=days,
                    client_profiles=[profile_by_id[cid] for cid in cids],
                    start_day=start_day,
                    end_day=end_day,
                    fault_rate=fault_rate,
                    secret=HMAC_SECRET,
                    checkpoint_states={cid: checkpoint_states[cid] for cid in cids if cid in checkpoint_states},
                    instruction_snapshot=instruction_snapshot,
                )
                futures[pool.submit(_shard_worker_entry, kw)] = shard_id
            for fut, shard_id in futures.items():
                shard_outputs[shard_id] = fut.result()

    # Merge shard totals and checkpoints
    merged_totals = {
        "orders": int(prior_totals.get("orders", 0)),
        "executed": int(prior_totals.get("executed", 0)),
        "rejected": int(prior_totals.get("rejected", 0)),
        "active_breaches": int(prior_totals.get("active_breaches", 0)),
        "passive_breaches": int(prior_totals.get("passive_breaches", 0)),
        "passive_cure_days": list(prior_totals.get("passive_cure_days", [])),
        "faults_injected": int(prior_totals.get("faults_injected", 0)),
        "faults_blocked": int(prior_totals.get("faults_blocked", 0)),
        "faults_executed": int(prior_totals.get("faults_executed", 0)),
        # A resumed run starts with a clean cancellation intent: only a stop
        # requested *during this invocation* may mark the run as stopped early.
        "stopped_early": False,
    }
    merged_checkpoints = {}
    merged_clients = {}
    last_day = start_day - 1
    for out in shard_outputs.values():
        t = out["totals"]
        for k in ("orders", "executed", "rejected", "active_breaches", "passive_breaches", "faults_injected", "faults_blocked", "faults_executed"):
            merged_totals[k] += t[k]
        merged_totals["passive_cure_days"].extend(t["passive_cure_days"])
        merged_totals["stopped_early"] = merged_totals["stopped_early"] or bool(t.get("stopped_early"))
        last_day = max(last_day, t["last_committed_day"])
        merged_checkpoints.update(out["checkpoints"])
        merged_clients.update(out["client_summaries"])

    # Aggregate portfolio returns and baselines
    n_days_completed = len(next(iter(merged_clients.values()))["returns"]) if merged_clients else 0
    agg_daily_returns = []
    if n_days_completed > 0:
        for d_idx in range(n_days_completed):
            vals = [cs["returns"][d_idx] for cs in merged_clients.values() if d_idx < len(cs["returns"])]
            agg_daily_returns.append(sum(vals) / len(vals))

    total_init = sum(cs["init_capital"] for cs in merged_clients.values())
    final_aum = sum(cs["final_value"] for cs in merged_clients.values())
    total_costs = sum(cs["costs"] for cs in merged_clients.values())
    avg_turnover = sum(cs["turnover"] for cs in merged_clients.values()) * (252.0 / max(n_days_completed, 1)) / max(len(merged_clients), 1)
    adherence = sum(cs["inside_band_days"] for cs in merged_clients.values()) / max(len(merged_clients) * max(n_days_completed, 1), 1)
    system_metrics = compute_performance_metrics(
        agg_daily_returns,
        turnover=avg_turnover,
        cost_drag=(total_costs / total_init) if total_init > 0 else 0.0,
        policy_band_adherence=adherence,
        seed=seed,
    )

    scenario_override = None if scenario in ("default", "", None) else scenario
    market_path = generate_market_data(seed=seed, days=days, scenario_override=scenario_override)
    universe = {a["id"]: a for a in load_asset_universe()["assets"]}
    trade_assets = [a for a in TRADE_ASSETS if a in universe]
    baselines = compute_baseline_strategies(market_path, trade_assets, seed=seed)

    elapsed = time.perf_counter() - t0
    cure_days = merged_totals["passive_cure_days"]
    summary = {
        "simulation_id": sim_id,
        "seed": seed,
        "scenario": scenario,
        "clients": clients,
        "days": days,
        "last_committed_day": last_day,
        "status": (
            "PAUSED"
            if (last_day < days and (stop_after_day is not None or merged_totals["stopped_early"]))
            else "COMPLETED"
        ),
        "orders": merged_totals["orders"],
        "executed": merged_totals["executed"],
        "rejected": merged_totals["rejected"],
        "active_breaches": merged_totals["active_breaches"],
        "passive_breaches": merged_totals["passive_breaches"],
        "passive_time_to_cure_avg_days": (sum(cure_days) / len(cure_days)) if cure_days else 0.0,
        "faults_injected": merged_totals["faults_injected"],
        "faults_blocked": merged_totals["faults_blocked"],
        "faults_executed": merged_totals["faults_executed"],
        "initial_aum": round(total_init, 2),
        "final_aum": round(final_aum, 2),
        "stopped_early": bool(merged_totals["stopped_early"]),
        "runtime_seconds": round(elapsed, 4),
        "system_metrics": system_metrics,
        "baselines": baselines,
    }

    with Session(engine) as session:
        run_row = session.query(SimulationRunRow).filter_by(id=sim_id).one()
        # An operator-imposed STOPPED must survive the computed PAUSED so that
        # "Stop" and "Pause" stay distinguishable in /api/simulation/status.
        if merged_totals["stopped_early"] and run_row.status == "STOPPED":
            summary["status"] = "STOPPED"
        run_row.last_committed_day = last_day
        run_row.status = summary["status"]
        run_row.checkpoint_json = json.dumps({"run_uid": run_uid, "totals": merged_totals, "clients": merged_checkpoints})
        run_row.summary_json = json.dumps(summary)
        run_row.updated_at = datetime.now(timezone.utc)
        session.commit()

    if export_results:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        (EXPORT_DIR / f"{sim_id}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    engine.dispose()
    return summary


def _multi_seed_worker(kwargs: dict) -> dict[str, Any]:
    return run_simulation_eval(**kwargs)


def run_multi_seed_eval(
    *,
    seeds: int = 10,
    clients: int = 50,
    days: int = 504,
    scenario: str = "default",
    fault_rate: float = 0.0,
    workers: int = 1,
    db_url: str | None = None,
) -> dict[str, Any]:
    from concurrent.futures import ProcessPoolExecutor
    import os
    import tempfile

    t0 = time.perf_counter()
    target_db = db_url or DATABASE_URL
    is_sqlite = target_db.startswith("sqlite")
    max_procs = min(seeds, max(1, (os.cpu_count() or 2) // 2), 5)

    runs = []
    if max_procs > 1 and is_sqlite:
        with tempfile.TemporaryDirectory() as tmpdir:
            tasks = [
                dict(
                    seed=42 + idx,
                    clients=clients,
                    days=days,
                    scenario=scenario,
                    fault_rate=fault_rate,
                    workers=1,
                    simulation_id=f"multiseed-s{42 + idx}-c{clients}-d{days}",
                    db_url=f"sqlite:///{Path(tmpdir) / f'seed_{42 + idx}.db'}",
                )
                for idx in range(seeds)
            ]
            with ProcessPoolExecutor(max_workers=max_procs) as pool:
                runs = list(pool.map(_multi_seed_worker, tasks))
        # Persist consolidated run summaries into primary DB
        engine = create_engine(target_db, future=True)
        Base.metadata.create_all(engine)
        now_utc = datetime.now(timezone.utc)
        with Session(engine) as session:
            for r in runs:
                existing = session.query(SimulationRunRow).filter_by(id=r["simulation_id"]).one_or_none()
                if existing is not None:
                    existing.status = r["status"]
                    existing.last_committed_day = r["last_committed_day"]
                    existing.summary_json = json.dumps(r)
                    existing.updated_at = now_utc
                else:
                    session.add(
                        SimulationRunRow(
                            id=r["simulation_id"],
                            seed=r["seed"],
                            scenario=r["scenario"],
                            client_count=r["clients"],
                            total_days=r["days"],
                            last_committed_day=r["last_committed_day"],
                            speed=1.0,
                            fault_rate=fault_rate,
                            status=r["status"],
                            checkpoint_json="{}",
                            summary_json=json.dumps(r),
                            created_at=now_utc,
                            updated_at=now_utc,
                        )
                    )
            session.commit()
    else:
        for idx in range(seeds):
            seed_val = 42 + idx
            runs.append(
                run_simulation_eval(
                    seed=seed_val,
                    clients=clients,
                    days=days,
                    scenario=scenario,
                    fault_rate=fault_rate,
                    workers=workers,
                    simulation_id=f"multiseed-s{seed_val}-c{clients}-d{days}",
                    db_url=db_url,
                )
            )
    total_runtime = time.perf_counter() - t0
    return {
        "seeds": seeds,
        "clients": clients,
        "days": days,
        "total_active_breaches": sum(r["active_breaches"] for r in runs),
        "total_executed": sum(r["executed"] for r in runs),
        "total_rejected": sum(r["rejected"] for r in runs),
        "mean_final_aum": round(sum(r["final_aum"] for r in runs) / max(len(runs), 1), 2),
        "mean_sharpe": round(sum(r["system_metrics"]["sharpe"] for r in runs) / max(len(runs), 1), 4),
        "runtime_seconds": round(total_runtime, 4),
        "runs": runs,
    }
