from __future__ import annotations
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

AUDIT_PATH = Path("data/storage/audit.json")
SECRET = "scenario-test-key-which-is-not-a-production-secret"

def _order(day, client_id="client-001", asset="ALFA", side="BUY", quantity=Decimal("1"), version=0, key=None):
    from app.compliance.ruleset import RULESET_HASH
    from app.compliance.order_hash import order_hash
    from app.schemas.contracts import Order
    price=Decimal("100")
    order=Order(order_id=f"order-{client_id}-{day}", client_id=client_id, asset_id=asset, side=side,
        quantity=quantity, limit_price=price, idempotency_key=key or f"{client_id}-{day}-{asset}",
        portfolio_version=version, market_version=f"market-{day}", ruleset_hash=RULESET_HASH, order_hash="pending")
    digest=order_hash(order)
    return order.model_copy(update={"order_hash":digest})

def run():
    from app.agents.orchestrator import Orchestrator
    from app.agents.simple_agents import (ProfilingAgent, MarketAgent, OptimizationAgent, RiskAgent,
        ComplianceAgent, ExecutionAgent, MonitoringAgent)
    from app.compliance.ruleset import evaluate
    from app.compliance.order_hash import order_hash
    from app.database.audit_chain import record_hash
    from app.database.models import (AgentExecution, AuditRecordRow, Base, Client, DecisionRow, ExecutionRow,
        LedgerPosting, OrderRow, Portfolio, SettlementRow, SessionLocal, engine)
    from app.execution.executor import Executor
    from app.market.generator import ASSETS, seeded_prices
    from app.schemas.contracts import Basket, StateSnapshot
    from app.simulation.triggers import optimization_trigger
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    session=SessionLocal()
    client_id="client-001" if engine.dialect.name!="postgresql" else f"client-001-{uuid4().hex[:12]}"
    if engine.dialect.name!="postgresql":
        # The deterministic SQLite scenario is a resettable test fixture; production
        # financial records remain append-only and PostgreSQL runs use unique clients.
        for model in (LedgerPosting, SettlementRow, ExecutionRow, DecisionRow, AuditRecordRow, AgentExecution,
                      OrderRow, Portfolio, Client):
            session.query(model).delete()
    session.add(Client(id=client_id))
    session.add(Portfolio(id=f"portfolio-{client_id}",client_id=client_id,cash=Decimal("10000"),version=0))
    session.flush()
    records=[]
    def audit(event, day, detail):
        payload={"event_type":event,"client_id":client_id,"day":day,"detail":detail}
        prev=records[-1]["record_hash"] if records else "0"*64
        digest=record_hash(prev,payload)
        records.append({"payload":payload,"previous_hash":prev,"record_hash":digest})
        # A successful executor already appended the authoritative execution audit
        # inside its transaction; don't duplicate that database event here.
        if detail.get("outcome")!="EXECUTED":
            db_previous=session.query(AuditRecordRow).filter_by(client_id=client_id).order_by(AuditRecordRow.id.desc()).first()
            db_prev_hash=db_previous.record_hash if db_previous else "0"*64
            session.add(AuditRecordRow(client_id=client_id,event_type=event,payload=json.dumps(payload,sort_keys=True),
                previous_hash=db_prev_hash,record_hash=record_hash(db_prev_hash,payload),created_at=datetime.now(timezone.utc)))
    prices=seeded_prices(seed=7,days=20)
    executor=Executor(client_id,Decimal("10000"),secret=SECRET)
    replay_order=None; replay_snapshot=None
    for day in range(1,21):
        decision_summary=None
        if day in (3,5,7):
            if day==7:
                order,snapshot=replay_order,replay_snapshot
            else:
                order=_order(day,client_id=client_id,asset="FOXTROT" if day==5 else "ALFA",version=executor.version,
                    key=f"{client_id}-repeat-buy-key" if day==3 else None)
                snapshot=StateSnapshot(client_id=client_id,portfolio_version=executor.version,cash=executor.cash,
                    quantities=executor.quantities,prices={a:Decimal("100") for a in ASSETS},
                    restricted_assets={"FOXTROT"} if day==5 else set(),eligible_assets=set(ASSETS),max_position_value=Decimal("5000"),
                    product_risk_bands={a:5 for a in ASSETS})
        else:
            order=None; snapshot=None
        agents=[ProfilingAgent(),MarketAgent(),OptimizationAgent(),RiskAgent(),ComplianceAgent(),ExecutionAgent(),MonitoringAgent()]
        def persist(agent_name, client_id, agent_day, instruction_version, status, input_data, output_data, created_at, error=None):
            session.add(AgentExecution(client_id=client_id,agent_name=agent_name,day=agent_day,
                instruction_version=instruction_version,status=status,input_json=json.dumps(input_data,default=str),
                output_json=json.dumps(output_data,default=str),error=error,created_at=created_at))
        orchestrator=Orchestrator(agents,persist)
        history=[[prices[a][i] for a in ASSETS] for i in range(day+1)]
        returns=[[(history[i][j]/history[i-1][j])-1 for j in range(len(ASSETS))] for i in range(1,len(history))]
        previous_value=executor.cash+sum((q*Decimal("100") for q in executor.quantities.values()),Decimal(0))
        payload={
            "market":{"day":day,"assets":list(ASSETS),"prices":{a:str(prices[a][day]) for a in ASSETS}},
            "returns":returns,"portfolio_returns":[sum(row)/len(row) for row in returns],
            "price_history":history,"asset_order":list(ASSETS),
            "portfolio_value":float(previous_value),"return":"0","holdings":dict(executor.quantities),
            "risk_tolerance":3,"risk_capacity":3,"decision_time":datetime(2026,1,1,tzinfo=timezone.utc),
            "hmac_secret":SECRET,"executor":executor,"db_session":session,
            "fill_price":Decimal("100"),"restricted_assets":list(snapshot.restricted_assets) if snapshot else []}
        trigger,trigger_reasons=optimization_trigger(initial=(day==1),policy_changed=(day==5),scheduled_review=(day==3))
        payload.update({"initial_review":day==1,"policy_changed":day==5,"scheduled_review":day==3,
            "rebalance_threshold":0.05,"portfolio_drift":0.0,"regime_changed":False,
            "optimization_trigger":trigger,"optimization_trigger_reasons":list(trigger_reasons)})
        if order:
            payload["basket"]=Basket(client_id=client_id,orders=[order])
            payload["state_snapshot"]=snapshot
        outputs=orchestrator.run_day(client_id,f"simulation-{client_id}",day,f"market-{day}",payload)
        if order:
            from app.compliance.ruleset import DEFAULT_RULESET
            compliance=outputs["compliance"]
            outcome=outputs["execution"]["outcome"]
            decision_summary={"order":order.model_dump(mode="json"),"status":compliance["status"],
                "passed_rules":compliance["passed_rules"],"failed_rules":compliance["failed_rules"],"outcome":outcome,
                "snapshot":snapshot.model_dump(mode="json"),"decision":compliance,
                "ruleset":payload.get("ruleset") or DEFAULT_RULESET,
                "decision_time":payload["decision_time"].isoformat()}
            if compliance["status"]=="REJECTED" and outcome!="DUPLICATE_NOOP":
                session.add(OrderRow(id=order.order_id,client_id=order.client_id,idempotency_key=order.idempotency_key,
                    order_hash=order.order_hash,status="REJECTED"))
            audit("decision",day,decision_summary)
            if day==3 and outcome=="EXECUTED":
                replay_order,replay_snapshot=order,snapshot
    AUDIT_PATH.write_text(json.dumps(records,indent=2),encoding="utf-8")
    session.commit()
    session.close()
    return f"scenario complete: 20 days, executed={sum(1 for r in records if r['payload']['detail']['outcome']=='EXECUTED')}, rejected={sum(1 for r in records if r['payload']['detail']['status']=='REJECTED')}"

def replay_latest():
    records=json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    item=next(r for r in reversed(records) if r["payload"]["event_type"]=="decision")
    return _replay_item(item)

def check_replay_item(item, *, secret=SECRET, ruleset_lookup=None, fallback_ruleset=None):
    from app.compliance.governance import ruleset_hash
    from app.compliance.ruleset import DEFAULT_RULESET, evaluate
    from app.schemas.contracts import Basket, Order, StateSnapshot
    detail=item["payload"]["detail"]
    # Re-run the pure function using the original frozen snapshot, order, time, and ruleset.
    orders_raw=detail.get("orders") or [detail["order"]]
    orders=[Order.model_validate(o) for o in orders_raw]
    snap=StateSnapshot.model_validate(detail["snapshot"])
    recorded_hash=(detail.get("decision") or {}).get("versions",{}).get("ruleset")
    recorded_ruleset=detail.get("ruleset")
    if recorded_ruleset is None and ruleset_lookup and recorded_hash in ruleset_lookup:
        recorded_ruleset=ruleset_lookup[recorded_hash]
    if recorded_ruleset is None:
        recorded_ruleset=fallback_ruleset if fallback_ruleset is not None else DEFAULT_RULESET
    if recorded_hash and ruleset_hash(recorded_ruleset)!=recorded_hash:
        return "MISMATCH"
    decision_time=detail.get("decision_time")
    now=datetime.fromisoformat(decision_time) if decision_time else datetime(2026,1,1,tzinfo=timezone.utc)
    decision=evaluate(Basket(client_id=orders[0].client_id,orders=orders),snap,
        now=now,secret=secret,ruleset=recorded_ruleset)
    if decision.model_dump(mode="json") != detail["decision"]:
        return "MISMATCH"
    return "MATCH"

def _replay_item(item):
    if check_replay_item(item)!="MATCH":
        raise AssertionError("decision replay mismatch")
    return "MATCH"

def replay_records(records, *, secret=SECRET, ruleset_lookup=None, fallback_ruleset=None):
    from app.database.audit_chain import verify_chain
    if not verify_chain(records):
        return "MISMATCH"
    decisions=[r for r in records if r["payload"]["event_type"]=="decision"]
    if not decisions:
        raise ValueError("audit log contains no decision records")
    for item in decisions:
        if check_replay_item(item,secret=secret,ruleset_lookup=ruleset_lookup,fallback_ruleset=fallback_ruleset)!="MATCH":
            return "MISMATCH"
    return f"MATCH {len(decisions)} decisions"

def replay_all():
    records=json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
    result=replay_records(records)
    if result=="MISMATCH":
        from app.database.audit_chain import verify_chain
        if not verify_chain(records):
            raise AssertionError("audit hash chain mismatch")
        raise AssertionError("decision replay mismatch")
    return result
