from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.orchestrator import Orchestrator
from app.agents.simple_agents import OptimizationAgent
from app.database.audit_chain import verify_chain
from app.database.models import AgentExecution, AuditRecordRow, Base, InstructionVersionRow
from app.instructions.envelope import clamp_with_report
from app.instructions.parser import parse_instruction
from app.instructions.schema import REQUIRED_SECTIONS
from app.instructions.versioning import AGENT_INSTRUCTION_DIRS, InstructionManager


def _copy_instructions(tmp_path: Path) -> tuple[Path, Path]:
    base = tmp_path / "agent_instructions"
    backups = tmp_path / "backups"
    shutil.copytree("agent_instructions", base)
    return base, backups


def test_all_eight_instruction_files_parse_with_all_required_sections():
    for folder in sorted(set(AGENT_INSTRUCTION_DIRS.values())):
        path = Path("agent_instructions") / folder / "instructions.md"
        assert path.exists(), f"missing {path}"
        parsed = parse_instruction(path.read_text(encoding="utf-8"), require_sections=True)
        for sec in REQUIRED_SECTIONS:
            assert sec in parsed.sections and parsed.sections[sec]
        assert parsed.clamped == []


def test_out_of_envelope_values_are_clamped_and_reported():
    clamped, report = clamp_with_report(
        {
            "rebalance_threshold": 0.99,
            "lambda_multiplier": 0.01,
            "turnover_cap": 5.0,
            "regime_hysteresis_days": 99,
        }
    )
    assert clamped == {
        "rebalance_threshold": 0.25,
        "lambda_multiplier": 0.25,
        "turnover_cap": 0.50,
        "regime_hysteresis_days": 30,
    }
    assert {item.field for item in report} == {
        "rebalance_threshold",
        "lambda_multiplier",
        "turnover_cap",
        "regime_hysteresis_days",
    }


def test_lowering_rebalance_threshold_increases_rebalance_count_in_controlled_run(tmp_path):
    base, backups = _copy_instructions(tmp_path)
    mgr = InstructionManager(base_dir=base, backup_dir=backups)

    def _run_with_threshold(thresh: float) -> int:
        txt = mgr.get("optimization")["content"]
        updated = txt.replace("rebalance_threshold: 0.05", f"rebalance_threshold: {thresh}")
        if f"rebalance_threshold: {thresh}" not in updated:
            lines = txt.splitlines()
            lines = [f"rebalance_threshold: {thresh}" if l.startswith("rebalance_threshold:") else l for l in lines]
            updated = "\n".join(lines) + "\n"
        mgr.save("optimization", updated, actor="quant-test")
        snap = mgr.snapshot()
        params = snap.parameters["optimization"]
        opt = OptimizationAgent()
        rebalances = 0
        from app.schemas.contracts import AgentInput
        drifts = [0.02, 0.04, 0.06, 0.03, 0.08, 0.01, 0.12]
        for day, drift in enumerate(drifts, start=1):
            out = opt.run(
                AgentInput(
                    client_id="c1",
                    simulation_id="sim-thresh",
                    day=day,
                    snapshot_version=f"v{day}",
                    payload={
                        "portfolio_drift": drift,
                        "rebalance_threshold": params["rebalance_threshold"],
                    },
                )
            )
            if out.payload["proposal"]["triggered"]:
                rebalances += 1
        return rebalances

    high_thresh_count = _run_with_threshold(0.10)
    low_thresh_count = _run_with_threshold(0.02)
    assert low_thresh_count > high_thresh_count


def test_versioning_backup_audit_diff_restore_and_frozen_snapshot(tmp_path):
    base, backups = _copy_instructions(tmp_path)
    mgr = InstructionManager(base_dir=base, backup_dir=backups)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)

    # Freeze snapshot BEFORE editing instructions
    frozen_snap = mgr.snapshot()
    initial_ver = frozen_snap.version_for("optimization")
    initial_thresh = frozen_snap.parameters["optimization"]["rebalance_threshold"]

    v1_text = mgr.get("optimization")["content"]
    v2_text = v1_text.replace("rebalance_threshold: 0.05", "rebalance_threshold: 0.12")
    saved = mgr.save("optimization", v2_text, actor="pm-lead", now=datetime(2026, 2, 1, tzinfo=timezone.utc), session=session)
    session.commit()

    assert saved["version"] == 2
    assert saved["parameters"]["rebalance_threshold"] == 0.12
    assert mgr.get("optimization")["parameters"]["rebalance_threshold"] == 0.12
    # Frozen snapshot used by running simulation remains immutable!
    assert frozen_snap.version_for("optimization") == initial_ver
    assert frozen_snap.parameters["optimization"]["rebalance_threshold"] == initial_thresh

    # Diff and restore
    diff_txt = mgr.diff("optimization", 1, 2)
    assert "-rebalance_threshold: 0.05" in diff_txt and "+rebalance_threshold: 0.12" in diff_txt
    restored = mgr.restore("optimization", 1, actor="pm-lead", now=datetime(2026, 2, 2, tzinfo=timezone.utc), session=session)
    session.commit()
    assert restored["version"] == 3 and restored["parameters"]["rebalance_threshold"] == 0.05

    # Verify DB version rows and hash-chained audit records
    assert session.query(InstructionVersionRow).count() == 2
    audits = session.query(AuditRecordRow).order_by(AuditRecordRow.id).all()
    assert len(audits) == 2
    assert verify_chain([{"payload": json.loads(r.payload), "previous_hash": r.previous_hash, "record_hash": r.record_hash} for r in audits])

    # Orchestrator records the frozen snapshot's instruction version in AgentExecution
    orch = Orchestrator(
        [OptimizationAgent()],
        lambda name, cid, day, ver, status, inp, out, ts, err=None: session.add(
            AgentExecution(
                client_id=cid,
                agent_name=name,
                day=day,
                instruction_version=ver,
                status=status,
                input_json=json.dumps(inp, default=str),
                output_json=json.dumps(out, default=str),
                error=err,
                created_at=ts,
            )
        ),
        instruction_snapshot=frozen_snap,
    )
    orch.run_day("__system__", "sim-frozen", 1, "v1", {"portfolio_drift": 0.0})
    session.commit()
    assert session.query(AgentExecution).one().instruction_version == initial_ver


def test_concurrent_instruction_edits_are_safe(tmp_path):
    base, backups = _copy_instructions(tmp_path)
    mgr = InstructionManager(base_dir=base, backup_dir=backups)
    orig = mgr.get("risk")["content"]

    def edit_worker(idx: int):
        thresh = round(0.02 + (idx % 10) * 0.01, 2)
        updated = orig.replace("rebalance_threshold: 0.05", f"rebalance_threshold: {thresh}")
        return mgr.save("risk", updated, actor=f"user-{idx}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(edit_worker, range(12)))
    versions = sorted(r["version"] for r in results)
    assert versions == list(range(2, 14))
    assert len(mgr.list_versions("risk")) == 13
