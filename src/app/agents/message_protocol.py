from datetime import datetime
from uuid import uuid4
from app.schemas.contracts import AgentMessage

def make_message(*,simulation_id,client_id,agent_name,task_id,input_version,output_version,status,payload=None,error=None):
    return AgentMessage(message_id=str(uuid4()),simulation_id=simulation_id,client_id=client_id,
        agent_name=agent_name,task_id=task_id,input_version=input_version,output_version=output_version,
        timestamp=datetime.now().astimezone(),status=status,payload=payload or {},error=error)
