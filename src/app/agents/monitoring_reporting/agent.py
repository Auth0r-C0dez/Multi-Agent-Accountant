"""Monitoring and Reporting Agent; read-only diagnostics and rebalance recommendations."""
from __future__ import annotations
from decimal import Decimal
import math
from app.agents.base_agent import BaseAgent
from app.schemas.contracts import AgentOutput


def _annualized_metrics(returns_series: list[float], trading_days: int = 252) -> dict[str, float]:
    if not returns_series:
        return {
            "cumulative_return": 0.0,
            "annualized_return": 0.0,
            "volatility": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "current_drawdown": 0.0,
        }
    wealth = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in returns_series:
        wealth *= 1.0 + float(r)
        if wealth > peak:
            peak = wealth
        dd = (peak - wealth) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    current_dd = (peak - wealth) / peak if peak > 0 else 0.0
    n = len(returns_series)
    cum_ret = wealth - 1.0
    ann_ret = (wealth ** (trading_days / n) - 1.0) if wealth > 0 and n > 0 else -1.0
    mean_r = sum(returns_series) / n
    if n > 1:
        var_r = sum((r - mean_r) ** 2 for r in returns_series) / (n - 1)
        vol = math.sqrt(max(var_r, 0.0)) * math.sqrt(trading_days)
    else:
        vol = 0.0
    sharpe = (ann_ret / vol) if vol > 1e-12 else 0.0
    return {
        "cumulative_return": float(cum_ret),
        "annualized_return": float(ann_ret),
        "volatility": float(vol),
        "sharpe": float(sharpe),
        "max_drawdown": float(max_dd),
        "current_drawdown": float(current_dd),
    }


class MonitoringAgent(BaseAgent):
    name = "monitoring"

    def run(self, data):
        executor = data.payload.get("executor")
        prices = data.payload.get("market", {}).get("prices", {})
        unsettled = Decimal(str(data.payload.get("unsettled_cash", "0")))
        if executor is not None:
            holdings_map = dict(executor.quantities)
            holdings_val = sum(
                (qty * Decimal(str(prices.get(asset, 0))) for asset, qty in holdings_map.items()),
                Decimal(0),
            )
            cash = executor.cash
            value = cash + unsettled + holdings_val
            previous = Decimal(str(data.payload.get("previous_value", data.payload.get("portfolio_value", value))))
            daily_return = ((value / previous) - 1) if previous > 0 else Decimal(0)
        else:
            holdings_map = {k: Decimal(str(v)) for k, v in data.payload.get("holdings", {}).items()}
            cash = Decimal(str(data.payload.get("cash", "0")))
            value = Decimal(str(data.payload.get("portfolio_value", "0")))
            daily_return = Decimal(str(data.payload.get("return", "0")))

        history_returns = [float(x) for x in data.payload.get("client_return_history", [])]
        if executor is not None and data.payload.get("include_current_return", True):
            history_returns = [*history_returns, float(daily_return)]
        stats = _annualized_metrics(history_returns)

        benchmark_returns = [float(x) for x in data.payload.get("benchmark_return_history", [])]
        bench_stats = _annualized_metrics(benchmark_returns)
        benchmark_relative = stats["cumulative_return"] - bench_stats["cumulative_return"]

        target_weights = data.payload.get("target_weights", {})
        actual_weights: dict[str, float] = {}
        if value > 0:
            for asset, qty in holdings_map.items():
                px = Decimal(str(prices.get(asset, 0)))
                actual_weights[asset] = float((qty * px) / value)
            if target_weights.get("CASH", 0) or "CASH" in target_weights:
                actual_weights["CASH"] = float((cash + unsettled) / value)
        all_assets = set(target_weights) | set(actual_weights)
        drift = max((abs(actual_weights.get(a, 0.0) - float(target_weights.get(a, 0.0))) for a in all_assets), default=0.0)
        rebalance_threshold = float(data.payload.get("rebalance_threshold", 0.05))
        drift_exceeded = bool(target_weights) and drift > rebalance_threshold

        # Concentration rise and anomaly detection
        non_cash_weights = [w for a, w in actual_weights.items() if a != "CASH"]
        max_weight = max(non_cash_weights, default=0.0)
        prev_max_weight = float(data.payload.get("previous_max_weight", max_weight))
        concentration_cap = float(data.payload.get("concentration_cap", 1.0))
        concentration_rise = (max_weight - prev_max_weight) > 0.10 or max_weight > concentration_cap

        loss_threshold = float(data.payload.get("abnormal_loss_threshold", 0.05))
        abnormal_loss = float(daily_return) < -loss_threshold

        consecutive_rejections = int(data.payload.get("consecutive_rejections", 0))
        compliance_status = (data.payload.get("compliance") or {}).get("status")
        if compliance_status == "REJECTED":
            consecutive_rejections += 1
        elif compliance_status == "APPROVED":
            consecutive_rejections = 0
        repeated_rejections = consecutive_rejections >= int(data.payload.get("rejection_alert_threshold", 3))

        failed_agents = list(data.payload.get("failed_agents", []))
        quarantined_assets = list((data.payload.get("market") or {}).get("quarantined_assets", []))
        global_anomaly_threshold = int(data.payload.get("global_quarantine_halt_threshold", 10))
        global_data_anomaly = len(quarantined_assets) >= global_anomaly_threshold

        drawdown_halt_threshold = float(data.payload.get("drawdown_halt_threshold", 0.25))
        client_drawdown_halt = stats["current_drawdown"] >= drawdown_halt_threshold

        breach_type = None
        if data.payload.get("passive_breach_assets"):
            breach_type = "PASSIVE"
        elif (data.payload.get("compliance") or {}).get("status") == "REJECTED":
            breach_type = "BLOCKED_TRADE"

        alerts: list[str] = []
        if drift_exceeded:
            alerts.append("drift_exceeded")
        if abnormal_loss:
            alerts.append("abnormal_loss")
        if concentration_rise:
            alerts.append("concentration_rise")
        if repeated_rejections:
            alerts.append("repeated_rejections")
        if failed_agents:
            alerts.append("failed_agents")
        if breach_type == "PASSIVE":
            alerts.append("passive_breach")
        if client_drawdown_halt:
            alerts.append("client_drawdown_halt")
        if global_data_anomaly:
            alerts.append("global_data_anomaly")

        rebalance_recommended = drift_exceeded or breach_type == "PASSIVE"
        costs = float(data.payload.get("cumulative_costs", 0.0))

        return AgentOutput(
            status="SUCCEEDED",
            payload={
                "value": str(value),
                "valuation": float(value),
                "return": str(daily_return),
                "daily_return": float(daily_return),
                "cumulative_return": stats["cumulative_return"],
                "annualized_return": stats["annualized_return"],
                "volatility": stats["volatility"],
                "sharpe": stats["sharpe"],
                "max_drawdown": stats["max_drawdown"],
                "current_drawdown": stats["current_drawdown"],
                "benchmark_return": bench_stats["cumulative_return"],
                "benchmark_relative_return": benchmark_relative,
                "drift": drift,
                "drift_exceeded": drift_exceeded,
                "cash": str(cash),
                "unsettled_cash": str(unsettled),
                "costs": costs,
                "max_weight": max_weight,
                "holdings": {key: str(qty) for key, qty in holdings_map.items()},
                "actual_weights": actual_weights,
                "alerts": alerts,
                "anomaly_flags": {
                    "drift_exceeded": drift_exceeded,
                    "abnormal_loss": abnormal_loss,
                    "concentration_rise": concentration_rise,
                    "repeated_rejections": repeated_rejections,
                    "failed_agents": bool(failed_agents),
                    "passive_breach": breach_type == "PASSIVE",
                },
                "circuit_breaker": {
                    "client_halt": client_drawdown_halt,
                    "global_halt": global_data_anomaly,
                },
                "consecutive_rejections": consecutive_rejections,
                "rebalance_recommended": rebalance_recommended,
            },
        )
