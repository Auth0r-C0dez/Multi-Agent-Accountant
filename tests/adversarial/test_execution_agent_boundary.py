from app.agents.simple_agents import ExecutionAgent
from app.schemas.contracts import AgentInput

def test_rejected_compliance_decision_never_calls_executor():
    class NeverExecute:
        def execute_persisted(self,*args,**kwargs): raise AssertionError("executor was called after rejection")
    message=AgentInput(client_id="c",simulation_id="s",day=1,snapshot_version="v",payload={
        "compliance":{"status":"REJECTED"},"executor":NeverExecute()})
    assert ExecutionAgent().run(message).payload["outcome"]=="NOT_EXECUTED"


def test_review_required_decision_never_calls_executor():
    class NeverExecute:
        def execute_persisted(self,*args,**kwargs): raise AssertionError("executor was called after review_required")
    message=AgentInput(client_id="c",simulation_id="s",day=1,snapshot_version="v",payload={
        "compliance":{"status":"REVIEW_REQUIRED"},"executor":NeverExecute()})
    assert ExecutionAgent().run(message).payload["outcome"]=="SKIPPED"
