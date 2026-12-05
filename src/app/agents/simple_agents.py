from decimal import Decimal
from app.estimation.covariance import ewma_covariance
from app.estimation.regime import classify_regime
from app.simulation.triggers import optimization_trigger
from app.market.analysis import MarketAnalysisEngine
from app.agents.base_agent import BaseAgent
from app.schemas.contracts import AgentOutput, Approval, Basket, StateSnapshot
from app.agents.risk_agent import RiskAgent
from app.agents.monitoring_reporting.agent import MonitoringAgent

class ProfilingAgent(BaseAgent):
    name="profiling"
    def run(self, data):
        if "client_profile" in data.payload:
            from app.agents.profiling.profiler import assess_profile
            result=assess_profile(data.payload["client_profile"],data.payload.get("as_of"))
            return AgentOutput(status="SUCCEEDED",payload=result.model_dump(mode="json"))
        tolerance=float(data.payload.get("risk_tolerance",3))
        capacity=float(data.payload.get("risk_capacity",3))
        score=min(tolerance,capacity)
        return AgentOutput(status="SUCCEEDED", payload={"risk_score":score,"risk_band":score,"flags":[]})
class MarketAgent(BaseAgent):
    name="market"
    def __init__(self, analysis_engine=None):
        self.analysis_engine=analysis_engine or MarketAnalysisEngine()
    def run(self, data):
        shared=data.payload.get("shared_market_snapshot")
        if shared is not None:
            snapshot=shared if hasattr(shared,"model_dump") else None
            payload_snap=snapshot.model_dump(mode="json") if snapshot is not None else shared
            return AgentOutput(status="SUCCEEDED",payload={"snapshot":payload_snap,
                "regime":payload_snap["regime"],"quarantined_assets":payload_snap["quarantined_assets"],
                "data_version":payload_snap["data_version"]})
        view=data.payload.get("point_in_time_view")
        if view is not None:
            snapshot=self.analysis_engine.build_snapshot(view)
            return AgentOutput(status="SUCCEEDED",payload={"snapshot":snapshot.model_dump(mode="json"),
                "regime":snapshot.regime,"quarantined_assets":snapshot.quarantined_assets,
                "data_version":snapshot.data_version})
        returns=data.payload.get("returns")
        covariance=ewma_covariance(returns).tolist() if returns is not None and len(returns)>1 else []
        regime=classify_regime(data.payload.get("volatility_percentile",0.5),data.payload.get("drawdown",0),data.payload.get("trend",0))
        return AgentOutput(status="SUCCEEDED", payload={**data.payload.get("market",{}),"covariance":covariance,"regime":regime})
class OptimizationAgent(BaseAgent):
    name="optimization"
    def __init__(self): self._optimizers={}
    def run(self, data):
        should_run,reasons=optimization_trigger(initial=data.payload.get("initial_review",False),
            drift=data.payload.get("portfolio_drift",0),threshold=data.payload.get("rebalance_threshold",0.05),
            policy_changed=data.payload.get("policy_changed",False),regime_changed=data.payload.get("regime_changed",False),
            scheduled_review=data.payload.get("scheduled_review",False),
            passive_breach=bool(data.payload.get("passive_breach_assets")),
            monitoring_recommended=bool(data.payload.get("monitoring_recommended",False)))
        if not should_run:
            return AgentOutput(status="SUCCEEDED",payload={"proposal":{"triggered":False,"reasons":[]}})
        optimization_request=data.payload.get("optimization_request")
        if optimization_request is not None:
            from app.optimization.optimizer import ParameterizedOptimizer
            key=(tuple(optimization_request["asset_ids"]),tuple(optimization_request["asset_classes"]),
                 len(optimization_request["scenario_returns"]))
            if key not in self._optimizers:
                self._optimizers[key]=ParameterizedOptimizer(*key[:2],scenario_count=key[2])
            result=self._optimizers[key].optimize(optimization_request)
            return AgentOutput(status="SUCCEEDED",payload={"proposal":{"triggered":True,"reasons":list(reasons),
                "optimization":dict(result)}})
        history=data.payload.get("price_history")
        if history is not None:
            from app.optimization.problem import long_only_weights
            weights=long_only_weights(history).tolist()
        else: weights=[]
        return AgentOutput(status="SUCCEEDED", payload={"proposal":{"triggered":True,"reasons":list(reasons),
            "weights":weights,"asset_order":data.payload.get("asset_order",[])}})
class ComplianceAgent(BaseAgent):
    name="compliance"
    def run(self, data):
        basket=data.payload.get("basket")
        if basket is None: return AgentOutput(status="SUCCEEDED",payload={"status":"SKIPPED","passed_rules":[],"failed_rules":[]})
        from app.compliance.ruleset import evaluate
        decision=evaluate(Basket.model_validate(basket),StateSnapshot.model_validate(data.payload["state_snapshot"]),
            now=data.payload["decision_time"],secret=data.payload["hmac_secret"],ruleset=data.payload.get("ruleset"))
        return AgentOutput(status="SUCCEEDED",payload=decision.model_dump(mode="json"))
class ExecutionAgent(BaseAgent):
    name="execution"
    def run(self, data):
        if data.payload.get("defer_current_bar_to_next_bar"):
            pending=data.payload.get("pending_execution")
            queued_next=None
            current_decision=data.payload.get("compliance",{})
            if current_decision.get("status")=="APPROVED" and data.payload.get("basket") is not None:
                queued_next={"basket":data.payload["basket"],"compliance":current_decision}
            if pending is None:
                status=current_decision.get("status")
                outcome="QUEUED_NEXT_BAR" if queued_next else ("NOT_EXECUTED" if status=="REJECTED" else "SKIPPED")
                return AgentOutput(status="SUCCEEDED",payload={"outcome":outcome,"queued_next_bar":queued_next})
            decision=pending["compliance"]
            basket_raw=pending["basket"]
            return self._execute_decision(data,decision,basket_raw,queued_next=queued_next)
        decision=data.payload.get("compliance",{})
        if decision.get("status")!="APPROVED":
            return AgentOutput(status="SUCCEEDED",payload={"outcome":"NOT_EXECUTED" if decision.get("status")=="REJECTED" else "SKIPPED"})
        return self._execute_decision(data,decision,data.payload["basket"])

    def _execute_decision(self, data, decision, basket_raw, queued_next=None):
        basket=Basket.model_validate(basket_raw); orders=basket.orders
        raw_approvals=decision.get("approvals") or [decision["approval"]]
        approvals=[Approval.model_validate(a) for a in raw_approvals]
        common=dict(restricted=set(data.payload["restricted_assets"]),
            quarantined=set(data.payload.get("quarantined_assets",[])),now=data.payload["decision_time"],
            ruleset_hash=data.payload.get("ruleset_hash"))
        if len(orders)==1:
            fill_px=data.payload.get("fill_prices",{}).get(orders[0].asset_id,data.payload["fill_price"])
            outcome=data.payload["executor"].execute_persisted(data.payload["db_session"],orders[0],approvals[0],
                fill_price=fill_px,**common)
        else:
            fill_prices=[data.payload.get("fill_prices",{}).get(order.asset_id,data.payload["fill_price"]) for order in orders]
            outcomes=data.payload["executor"].execute_basket_persisted(data.payload["db_session"],orders,approvals,
                fill_prices=fill_prices,**common)
            outcome="EXECUTED" if all(x=="EXECUTED" for x in outcomes) else outcomes
        payload={"outcome":outcome}
        if queued_next is not None:
            payload["queued_next_bar"]=queued_next
        return AgentOutput(status="SUCCEEDED",payload=payload)
