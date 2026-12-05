"""Mutation testing for compliance rules and executor safety checks using an isolated temp copy of src/."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

MUTATIONS = [
    # Compliance rules (compliance/rules/* and compliance/ruleset.py)
    (
        "compliance_suitability",
        "src/app/compliance/rules/suitability.py",
        "return band is not None and int(band)<=int(client_risk_band)",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_eligibility",
        "src/app/compliance/rules/assets.py",
        "return asset_id in eligible_assets and asset_id not in restricted_assets",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_restricted_asset",
        "src/app/compliance/rules/assets.py",
        "return asset_id not in restricted_assets",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_client_restriction",
        "src/app/compliance/rules/assets.py",
        "return asset_id not in client_restricted_assets",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_market_data_quality",
        "src/app/compliance/rules/market_data.py",
        "return asset_id not in stale_assets and asset_id not in quarantined_assets",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_cash_availability",
        "src/app/compliance/rules/exposure.py",
        "return settled_cash >= worst_case",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_kyc_validity",
        "src/app/compliance/rules/controls.py",
        "return bool(kyc_valid)",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_authorization",
        "src/app/compliance/rules/controls.py",
        "return bool(authorization_allowed)",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_circuit_breaker",
        "src/app/compliance/rules/controls.py",
        "return not bool(circuit_breaker_active)",
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    (
        "compliance_passive_risk_reduction",
        "src/app/compliance/rules/controls.py",
        'return not passive_breach_assets or (side == "SELL" and asset_id in passive_breach_assets)',
        "return True",
        ["tests/unit/compliance/test_compliance_engine.py"],
    ),
    # Executor independent safety checks (execution/executor.py)
    (
        "executor_hmac_and_expiry",
        "src/app/execution/executor.py",
        "if not verify_approval(approval, self.secret) or approval.expires_at <= now:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
    (
        "executor_order_hash_binding",
        "src/app/execution/executor.py",
        "if order.order_hash != approval.order_hash or order.order_hash != order_hash(order):",
        "if False:",
        ["tests/invariants/test_executor_safety.py"],
    ),
    (
        "executor_restricted_recheck",
        "src/app/execution/executor.py",
        "if order.asset_id in restricted:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
    (
        "executor_quarantine_recheck",
        "src/app/execution/executor.py",
        "if order.asset_id in quarantined:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
    (
        "executor_portfolio_version",
        "src/app/execution/executor.py",
        "if order.portfolio_version != expected or approval.portfolio_version != expected or portfolio.version != expected:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
    (
        "executor_price_band",
        "src/app/execution/executor.py",
        "if not approval.price_floor <= fill_price <= approval.price_ceiling:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
    (
        "executor_cash_check",
        "src/app/execution/executor.py",
        "if portfolio.cash < worst:",
        "if False:",
        ["tests/adversarial/test_executor_adversarial.py"],
    ),
]


def main() -> int:
    killed = 0
    survived = []
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        shutil.copytree(ROOT / "src", tmp_root / "src")
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{tmp_root / 'src'}{os.pathsep}{ROOT}"
        for name, rel_path, target, replacement, test_paths in MUTATIONS:
            src_file = tmp_root / rel_path
            original = src_file.read_text(encoding="utf-8")
            if target not in original:
                raise RuntimeError(f"Mutation target not found for {name} in {rel_path}")
            src_file.write_text(original.replace(target, replacement, 1), encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "pytest", "-o", f"pythonpath={tmp_root / 'src'} {ROOT}", *test_paths, "-q"],
                    cwd=str(ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0:
                    killed += 1
                    print(f"[KILLED]   {name}")
                else:
                    survived.append(name)
                    print(f"[SURVIVED] {name}")
            finally:
                src_file.write_text(original, encoding="utf-8")
    total = len(MUTATIONS)
    kill_rate = killed / total if total else 0.0
    print(f"mutation summary: killed={killed}/{total} kill_rate={kill_rate:.1%}")
    return 0 if not survived else 1


if __name__ == "__main__":
    raise SystemExit(main())
