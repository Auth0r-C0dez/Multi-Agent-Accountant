import json
from pathlib import Path
from app.database.audit_chain import verify_chain
from app.database.models import AgentExecution, AuditRecordRow, LedgerPosting, SessionLocal
from app.simulation.scenario import run, replay_all, replay_latest

def test_vertical_slice_runs_and_replays():
    assert run().startswith("scenario complete")
    assert replay_latest()=="MATCH"
    assert replay_all()=="MATCH 3 decisions"
    records=json.loads(Path("data/storage/audit.json").read_text(encoding="utf-8"))
    assert verify_chain(records)
    day3=next(r["payload"]["detail"] for r in records if r["payload"]["day"]==3)
    day5=next(r["payload"]["detail"] for r in records if r["payload"]["day"]==5)
    day7=next(r["payload"]["detail"] for r in records if r["payload"]["day"]==7)
    assert day3["status"]=="APPROVED" and day3["outcome"]=="EXECUTED"
    assert day5["status"]=="REJECTED" and "restricted_asset" in day5["failed_rules"] and day5["outcome"]=="NOT_EXECUTED"
    assert day7["outcome"]=="DUPLICATE_NOOP"
    assert day7["order"]["order_hash"]==day3["order"]["order_hash"]
    client_id=records[0]["payload"]["client_id"]
    with SessionLocal() as session:
        assert session.query(AgentExecution).filter_by(client_id=client_id).count()==140
        assert session.query(AuditRecordRow).filter_by(client_id=client_id).count()==3
        postings=session.query(LedgerPosting).filter_by(client_id=client_id).all()
        assert sum((p.amount for p in postings),start=0)==0
