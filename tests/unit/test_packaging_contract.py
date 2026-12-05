from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[2]

def test_runtime_requirements_are_exactly_pinned_and_secret_is_placeholder():
    requirements=(ROOT/"requirements.in").read_text(encoding="utf-8").splitlines()
    assert requirements and all(re.fullmatch(r"[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[^=\s]+",line.strip()) for line in requirements)
    lock=(ROOT/"requirements.lock").read_text(encoding="utf-8")
    assert "--hash=sha256:" in lock
    example=(ROOT/".env.example").read_text(encoding="utf-8")
    secret=next(line.split("=",1)[1] for line in example.splitlines() if line.startswith("HMAC_SECRET="))
    assert secret.startswith("replace-") and len(secret)>=32
