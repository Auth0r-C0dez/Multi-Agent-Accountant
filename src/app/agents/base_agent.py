from abc import ABC, abstractmethod
from app.schemas.contracts import AgentInput, AgentOutput

class BaseAgent(ABC):
    name = "base"
    instruction_version = "1"
    @abstractmethod
    def run(self, data: AgentInput) -> AgentOutput: ...
