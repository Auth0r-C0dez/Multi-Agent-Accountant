from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database.models import AgentExecution
from app.dependencies import get_instruction_manager, get_session
from app.instructions.versioning import InstructionManager

router = APIRouter(prefix="/api/agents", tags=["agents"])


class InstructionUpdateBody(BaseModel):
    content: str = Field(min_length=1)
    actor: str = Field(default="operator", min_length=1)


class InstructionRestoreBody(BaseModel):
    version: int = Field(ge=1)
    actor: str = Field(default="operator", min_length=1)


@router.get("")
def list_agents(mgr: InstructionManager = Depends(get_instruction_manager), session: Session = Depends(get_session)):
    active = mgr.reload()
    items = []
    for folder, info in active.items():
        latest = session.query(AgentExecution).filter_by(agent_name=folder).order_by(AgentExecution.id.desc()).first()
        items.append(
            {
                "agent_name": folder,
                "version": info["version"],
                "content_hash": info["content_hash"],
                "parameters": info["parameters"],
                "read_only": info["read_only"],
                "last_status": latest.status if latest else "IDLE",
            }
        )
    return {"agents": items}


@router.get("/{agent_name}/executions")
def list_agent_executions(agent_name: str, limit: int = 50, session: Session = Depends(get_session)):
    rows = (
        session.query(AgentExecution)
        .filter_by(agent_name=agent_name)
        .order_by(AgentExecution.id.desc())
        .limit(limit)
        .all()
    )
    return {
        "agent_name": agent_name,
        "executions": [
            {
                "id": r.id,
                "client_id": r.client_id,
                "day": r.day,
                "instruction_version": r.instruction_version,
                "status": r.status,
                "error": r.error,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/{agent_name}/instructions")
def get_agent_instructions(agent_name: str, mgr: InstructionManager = Depends(get_instruction_manager)):
    try:
        return mgr.get(agent_name)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{agent_name}/instructions")
def update_agent_instructions(
    agent_name: str,
    body: InstructionUpdateBody,
    mgr: InstructionManager = Depends(get_instruction_manager),
    session: Session = Depends(get_session),
):
    try:
        res = mgr.save(agent_name, body.content, actor=body.actor, session=session)
        session.commit()
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{agent_name}/instructions/versions")
def list_instruction_versions(agent_name: str, mgr: InstructionManager = Depends(get_instruction_manager)):
    try:
        return {"agent_name": agent_name, "versions": mgr.list_versions(agent_name)}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{agent_name}/instructions/diff")
def diff_instructions(
    agent_name: str,
    from_version: int = Query(ge=1),
    to_version: int = Query(ge=1),
    mgr: InstructionManager = Depends(get_instruction_manager),
):
    try:
        return {"agent_name": agent_name, "diff": mgr.diff(agent_name, from_version, to_version)}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{agent_name}/instructions/restore")
def restore_instructions(
    agent_name: str,
    body: InstructionRestoreBody,
    mgr: InstructionManager = Depends(get_instruction_manager),
    session: Session = Depends(get_session),
):
    try:
        res = mgr.restore(agent_name, body.version, actor=body.actor, session=session)
        session.commit()
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
