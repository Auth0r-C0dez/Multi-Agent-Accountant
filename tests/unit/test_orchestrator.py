import pytest
from app.agents.base_agent import BaseAgent
from app.agents.orchestrator import Orchestrator

class FailingAgent(BaseAgent):
    name="failing"
    def run(self,data): raise RuntimeError("intentional failure")

def test_agent_error_is_persisted_as_failure_and_propagated():
    saved=[]
    orchestrator=Orchestrator([FailingAgent()],lambda *args: saved.append(args))
    with pytest.raises(RuntimeError,match="intentional failure"):
        orchestrator.run_day("c","s",1,"v1",{})
    assert len(saved)==1
    assert saved[0][4]=="FAILED"
    assert saved[0][-1]=="intentional failure"
