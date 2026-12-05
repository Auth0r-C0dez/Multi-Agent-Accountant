"""Versioned, audited, hot-reloadable instruction manager with frozen simulation snapshots."""
from __future__ import annotations
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
import tempfile
from app.agents.orchestrator import FrozenInstructionSnapshot
from app.database.audit_chain import record_hash
from app.database.models import AuditRecordRow, Client, InstructionVersionRow
from app.instructions.parser import parse_instruction, render_with_parameters

AGENT_INSTRUCTION_DIRS: dict[str, str] = {
    "global": "global",
    "profiling": "profiling",
    "market": "market_analysis",
    "market_analysis": "market_analysis",
    "optimization": "portfolio_optimization",
    "portfolio_optimization": "portfolio_optimization",
    "risk": "risk_management",
    "risk_management": "risk_management",
    "compliance": "compliance",
    "execution": "trade_execution",
    "trade_execution": "trade_execution",
    "monitoring": "monitoring_reporting",
    "monitoring_reporting": "monitoring_reporting",
}

READ_ONLY_AGENTS: frozenset[str] = frozenset({"compliance"})
SYSTEM_AUDIT_CLIENT_ID = "__system__"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".inst_", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


class InstructionManager:
    def __init__(
        self,
        base_dir: Path | str = Path("agent_instructions"),
        backup_dir: Path | str = Path("storage/instruction_backups"),
    ):
        self.base_dir = Path(base_dir)
        self.backup_dir = Path(backup_dir)
        self._lock = RLock()
        self._active: dict[str, dict] = {}
        self.reload()

    def _canonical_agent(self, agent_name: str) -> str:
        if agent_name not in AGENT_INSTRUCTION_DIRS:
            raise ValueError(f"unknown instruction agent: {agent_name}")
        return AGENT_INSTRUCTION_DIRS[agent_name]

    def _file_for(self, agent_name: str) -> Path:
        folder = self._canonical_agent(agent_name)
        return self.base_dir / folder / "instructions.md"

    def _backups_for(self, agent_name: str) -> list[Path]:
        folder = self._canonical_agent(agent_name)
        bdir = self.backup_dir / folder
        if not bdir.exists():
            return []
        return sorted(bdir.glob("v*.md"), key=lambda p: int(p.stem.split("_")[0][1:]))

    def reload(self) -> dict[str, dict]:
        with self._lock:
            loaded: dict[str, dict] = {}
            for folder in sorted(set(AGENT_INSTRUCTION_DIRS.values())):
                path = self.base_dir / folder / "instructions.md"
                if not path.exists():
                    continue
                text = path.read_text(encoding="utf-8")
                parsed = parse_instruction(text, require_sections=True)
                backups = self._backups_for(folder)
                version = len(backups) + 1
                loaded[folder] = {
                    "agent_name": folder,
                    "version": version,
                    "content": text,
                    "content_hash": parsed.content_hash,
                    "parameters": parsed.parameters.model_dump(),
                    "clamped": [c.model_dump() for c in parsed.clamped],
                    "read_only": folder in READ_ONLY_AGENTS,
                }
            self._active = loaded
            return {k: dict(v) for k, v in self._active.items()}

    def get(self, agent_name: str) -> dict:
        with self._lock:
            folder = self._canonical_agent(agent_name)
            if folder not in self._active:
                self.reload()
            if folder not in self._active:
                raise FileNotFoundError(f"instruction file not found for {agent_name}")
            return dict(self._active[folder])

    def snapshot(self) -> FrozenInstructionSnapshot:
        """Create an immutable frozen instruction snapshot for an entire simulation run."""
        with self._lock:
            if not self._active:
                self.reload()
            versions: dict[str, str] = {}
            parameters: dict[str, dict] = {}
            for alias, folder in AGENT_INSTRUCTION_DIRS.items():
                if folder in self._active:
                    info = self._active[folder]
                    versions[alias] = f"v{info['version']}:{info['content_hash'][:12]}"
                    parameters[alias] = dict(info["parameters"])
            return FrozenInstructionSnapshot(versions=versions, parameters=parameters)

    def _record_audit(self, session, folder: str, event_type: str, payload: dict, now: datetime) -> None:
        if session.query(Client).filter_by(id=SYSTEM_AUDIT_CLIENT_ID).one_or_none() is None:
            session.add(Client(id=SYSTEM_AUDIT_CLIENT_ID))
            session.flush()
        prev = (
            session.query(AuditRecordRow)
            .filter_by(client_id=SYSTEM_AUDIT_CLIENT_ID)
            .order_by(AuditRecordRow.id.desc())
            .first()
        )
        prev_hash = prev.record_hash if prev else "0" * 64
        session.add(
            AuditRecordRow(
                client_id=SYSTEM_AUDIT_CLIENT_ID,
                event_type=event_type,
                payload=json.dumps(payload, sort_keys=True, default=str),
                previous_hash=prev_hash,
                record_hash=record_hash(prev_hash, payload),
                created_at=now,
            )
        )

    def save(
        self,
        agent_name: str,
        content: str,
        *,
        actor: str = "operator",
        now: datetime | None = None,
        session=None,
    ) -> dict:
        folder = self._canonical_agent(agent_name)
        if folder in READ_ONLY_AGENTS:
            raise PermissionError("compliance instruction file is read-only for hard rules")
        parsed = parse_instruction(content, require_sections=True)
        normalized_content = render_with_parameters(content, parsed.parameters)
        final_hash = hashlib.sha256(normalized_content.encode("utf-8")).hexdigest()
        now = now or datetime.now(timezone.utc)

        with self._lock:
            path = self._file_for(folder)
            backups = self._backups_for(folder)
            prior_version = len(backups) + 1
            if path.exists():
                prior_text = path.read_text(encoding="utf-8")
                prior_hash = hashlib.sha256(prior_text.encode("utf-8")).hexdigest()[:12]
                backup_path = self.backup_dir / folder / f"v{prior_version}_{prior_hash}.md"
                _atomic_write_text(backup_path, prior_text)
            new_version = prior_version + 1
            _atomic_write_text(path, normalized_content)

            if session is not None:
                session.add(
                    InstructionVersionRow(
                        agent_name=folder,
                        version=new_version,
                        content_hash=final_hash,
                        content=normalized_content,
                        parameters_json=json.dumps(parsed.parameters.model_dump(), sort_keys=True),
                        actor=actor,
                        created_at=now,
                    )
                )
                self._record_audit(
                    session,
                    folder,
                    "instruction_updated",
                    {
                        "agent_name": folder,
                        "previous_version": prior_version,
                        "new_version": new_version,
                        "content_hash": final_hash,
                        "actor": actor,
                        "clamped": [c.model_dump() for c in parsed.clamped],
                    },
                    now,
                )
                session.flush()

            entry = {
                "agent_name": folder,
                "version": new_version,
                "content": normalized_content,
                "content_hash": final_hash,
                "parameters": parsed.parameters.model_dump(),
                "clamped": [c.model_dump() for c in parsed.clamped],
                "read_only": False,
            }
            self._active[folder] = entry
            return dict(entry)

    def version_text(self, agent_name: str, version: int) -> str:
        folder = self._canonical_agent(agent_name)
        with self._lock:
            current = self.get(folder)
            if version == current["version"]:
                return current["content"]
            for bpath in self._backups_for(folder):
                if bpath.stem.startswith(f"v{version}_"):
                    return bpath.read_text(encoding="utf-8")
            raise FileNotFoundError(f"version {version} not found for {folder}")

    def list_versions(self, agent_name: str) -> list[dict]:
        folder = self._canonical_agent(agent_name)
        with self._lock:
            current = self.get(folder)
            items = []
            for bpath in self._backups_for(folder):
                ver = int(bpath.stem.split("_")[0][1:])
                txt = bpath.read_text(encoding="utf-8")
                items.append(
                    {
                        "version": ver,
                        "content_hash": hashlib.sha256(txt.encode("utf-8")).hexdigest(),
                        "active": False,
                    }
                )
            items.append(
                {
                    "version": current["version"],
                    "content_hash": current["content_hash"],
                    "active": True,
                }
            )
            return items

    def diff(self, agent_name: str, version_a: int, version_b: int) -> str:
        text_a = self.version_text(agent_name, version_a).splitlines(keepends=True)
        text_b = self.version_text(agent_name, version_b).splitlines(keepends=True)
        return "".join(
            difflib.unified_diff(
                text_a,
                text_b,
                fromfile=f"{agent_name}@v{version_a}",
                tofile=f"{agent_name}@v{version_b}",
            )
        )

    def restore(
        self,
        agent_name: str,
        version: int,
        *,
        actor: str = "operator",
        now: datetime | None = None,
        session=None,
    ) -> dict:
        folder = self._canonical_agent(agent_name)
        if folder in READ_ONLY_AGENTS:
            raise PermissionError("compliance instruction file is read-only for hard rules")
        target_text = self.version_text(folder, version)
        return self.save(folder, target_text, actor=actor, now=now, session=session)
