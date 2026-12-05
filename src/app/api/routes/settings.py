from pathlib import Path
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
import yaml
from app.compliance.governance import PROTECTED_CEILINGS, PROTECTED_FLOORS
from app.instructions.schema import FORBIDDEN_OVERRIDE_KEYS

router = APIRouter(prefix="/api/settings", tags=["settings"])
CONFIG_DIR = Path("configs")


class SettingsUpdateRequest(BaseModel):
    simulation: dict | None = None
    execution: dict | None = None
    risk_limits: dict | None = None


_RUNTIME_OVERRIDES: dict[str, dict] = {}


def _load_yaml(name: str) -> dict:
    path = CONFIG_DIR / f"{name}.yaml"
    base = yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}
    return {**base, **_RUNTIME_OVERRIDES.get(name, {})}


def _check_safe_settings(data: dict) -> None:
    for k, v in data.items():
        if k in PROTECTED_FLOORS:
            if v != PROTECTED_FLOORS[k]:
                raise HTTPException(status_code=400, detail=f"cannot weaken protected rule: {k}")
        elif k in FORBIDDEN_OVERRIDE_KEYS:
            raise HTTPException(status_code=400, detail=f"cannot weaken protected rule: {k}")
        if k in PROTECTED_CEILINGS and isinstance(v, (int, float)) and v > PROTECTED_CEILINGS[k]:
            raise HTTPException(status_code=400, detail=f"protected limit exceeded: {k}")


@router.get("")
def get_settings():
    return {
        "simulation": _load_yaml("simulation"),
        "portfolio": _load_yaml("portfolio"),
        "risk_limits": _load_yaml("risk_limits"),
        "execution": _load_yaml("execution"),
    }


@router.put("")
def update_settings(body: SettingsUpdateRequest):
    updated = {}
    for section, data in (
        ("simulation", body.simulation),
        ("execution", body.execution),
        ("risk_limits", body.risk_limits),
    ):
        if data is not None:
            _check_safe_settings(data)
            merged = {**_load_yaml(section), **data}
            _RUNTIME_OVERRIDES[section] = merged
            updated[section] = merged
    return {"status": "VALIDATED", "settings": updated}
