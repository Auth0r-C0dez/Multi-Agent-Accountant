# Contracts

The canonical Pydantic contracts live in `src/app/schemas/contracts.py`: all agent input/output models, `AgentMessage`, `Order`, `Basket`, `StateSnapshot`, `Approval`, `Decision`, and `AuditRecord`. Each agent receives a typed input and returns a typed result; errors are represented as failed executions, never successful empty results. Timestamps are explicit payload fields and pure compliance does not read a clock.
