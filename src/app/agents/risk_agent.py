"""Risk Management Agent; deliberately has no optimizer dependency."""
from app.agents.base_agent import BaseAgent
from app.risk.engine import evaluate_portfolio
from app.risk.var import historical_var
from app.schemas.contracts import AgentOutput

class RiskAgent(BaseAgent):
    name="risk"
    def run(self, data):
        if "weights" in data.payload and "asset_metadata" in data.payload:
            weights=data.payload["weights"]; current=data.payload.get("current_weights",weights)
            common=dict(returns=data.payload["returns"],assets=data.payload["asset_metadata"],
                portfolio_value=data.payload["portfolio_value"],limits=data.payload["limits"],
                confidence=data.payload.get("confidence",.95),liquidity_inputs=data.payload.get("liquidity_inputs"),
                scenario_shocks=data.payload.get("scenario_shocks"))
            current_report=evaluate_portfolio(weights=current,**common)
            post_trade=evaluate_portfolio(weights=weights,**common)
            return AgentOutput(status="SUCCEEDED",payload={"status":post_trade["status"],"current":current_report,
                "post_trade":post_trade,"breached_limits":post_trade["breached_limits"],
                "suggested_adjustment":[b["suggested_adjustment"] for b in post_trade["breached_limits"]]})
        returns=data.payload.get("portfolio_returns",[]); value=float(data.payload.get("portfolio_value",0))
        var=historical_var(returns) if len(returns)>1 else 0.0
        return AgentOutput(status="SUCCEEDED",payload={"risk_score":1,"historical_var95":var,"var_cash":var*value})
