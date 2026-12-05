import json
import shutil
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.dependencies import get_file_manager, get_instruction_manager, get_session
from app.files.manager import FileManager
from app.instructions.versioning import InstructionManager
from app.main import app


def _make_test_client(tmp_path):
    db_path = tmp_path / "api_test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionFactory = sessionmaker(engine, expire_on_commit=False)

    fm = FileManager(root_dir=tmp_path / "files", backup_dir=tmp_path / "file_backups", max_bytes=2048)
    inst_dir = tmp_path / "agent_instructions"
    shutil.copytree("agent_instructions", inst_dir)
    im = InstructionManager(base_dir=inst_dir, backup_dir=tmp_path / "inst_backups")

    def override_session():
        with SessionFactory() as s:
            yield s

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_file_manager] = lambda: fm
    app.dependency_overrides[get_instruction_manager] = lambda: im
    return TestClient(app), fm


def test_full_rest_api_contract_and_sse_and_replay(tmp_path):
    client, _ = _make_test_client(tmp_path)
    try:
        # Health & OpenAPI
        assert client.get("/api/health").status_code == 200
        schema = client.get("/openapi.json")
        assert schema.status_code == 200 and "/api/compliance/decisions/{decision_id}/replay" in schema.json()["paths"]

        # Simulation start -> pause -> resume -> status -> events -> SSE stream
        start_res = client.post(
            "/api/simulation/start",
            json={"seed": 7, "clients": 4, "days": 10, "stop_after_day": 5, "simulation_id": "api-sim"},
        )
        assert start_res.status_code == 200 and start_res.json()["status"] == "PAUSED"

        resume_res = client.post("/api/simulation/resume", json={"simulation_id": "api-sim"})
        assert resume_res.status_code == 200 and resume_res.json()["status"] == "COMPLETED"

        status_res = client.get("/api/simulation/status", params={"simulation_id": "api-sim"})
        assert status_res.status_code == 200 and status_res.json()["last_committed_day"] == 10

        events_res = client.get("/api/simulation/events", params={"simulation_id": "api-sim"})
        assert events_res.status_code == 200 and len(events_res.json()["events"]) == 10

        sse_res = client.get("/api/simulation/stream", params={"simulation_id": "api-sim"})
        assert sse_res.status_code == 200
        assert "text/event-stream" in sse_res.headers["content-type"]
        assert "event: status" in sse_res.text and "event: day_completed" in sse_res.text

        # Pause & Stop & Reset endpoints
        assert client.post("/api/simulation/pause", json={"simulation_id": "api-sim"}).status_code == 200
        assert client.post("/api/simulation/stop", json={"simulation_id": "api-sim"}).status_code == 200

        # Dashboard
        dash = client.get("/api/dashboard/summary")
        assert dash.status_code == 200 and "aum" in dash.json()
        assert client.get("/api/dashboard/activity").status_code == 200

        # Clients & Portfolios
        clients_list = client.get("/api/clients")
        assert clients_list.status_code == 200 and len(clients_list.json()["clients"]) == 50
        assert client.get("/api/clients/client-004").status_code == 200
        assert client.get("/api/clients/client-004/policy").status_code == 200
        assert client.get("/api/clients/client-004/risk").status_code == 200

        pfs = client.get("/api/portfolios").json()["portfolios"]
        assert pfs
        pf_cid = pfs[0]["client_id"]
        assert client.get(f"/api/portfolios/{pf_cid}").status_code == 200
        assert client.get(f"/api/portfolios/{pf_cid}/holdings").status_code == 200
        assert client.get(f"/api/portfolios/{pf_cid}/transactions").status_code == 200

        # Agents & Instructions
        assert client.get("/api/agents").status_code == 200
        assert client.get("/api/agents/monitoring/executions").status_code == 200
        inst_get = client.get("/api/agents/optimization/instructions")
        assert inst_get.status_code == 200
        new_content = inst_get.json()["content"].replace("rebalance_threshold: 0.05", "rebalance_threshold: 0.09")
        assert client.put("/api/agents/optimization/instructions", json={"content": new_content, "actor": "api-test"}).status_code == 200
        assert client.put("/api/agents/compliance/instructions", json={"content": new_content, "actor": "api-test"}).status_code == 403
        assert client.get("/api/agents/optimization/instructions/versions").status_code == 200
        assert client.get("/api/agents/optimization/instructions/diff", params={"from_version": 1, "to_version": 2}).status_code == 200
        assert client.post("/api/agents/optimization/instructions/restore", json={"version": 1, "actor": "api-test"}).status_code == 200

        # Market
        assert client.get("/api/market/snapshot").status_code == 200
        assert client.get("/api/market/regime").status_code == 200
        assert client.get("/api/market/correlation").status_code == 200
        assert client.get("/api/market/quarantined").status_code == 200

        # Trades & Compliance + Replay + Circuit breaker
        assert client.get("/api/trades/orders").status_code == 200
        assert client.get("/api/trades/executions").status_code == 200
        assert client.get("/api/trades/settlements").status_code == 200

        decs = client.get("/api/compliance/decisions").json()["decisions"]
        if decs:
            did = decs[0]["id"]
            assert client.get(f"/api/compliance/decisions/{did}").status_code == 200
            rep = client.post(f"/api/compliance/decisions/{did}/replay")
            assert rep.status_code == 200 and rep.json()["replay_status"] == "MATCH"
        assert client.get("/api/compliance/rulesets").status_code == 200
        assert client.get("/api/compliance/breaches").status_code == 200
        assert client.post(
            "/api/compliance/circuit-breaker/clear",
            json={"client_id": pf_cid, "operator_id": "agent:auto", "is_human": False, "reason": "auto"},
        ).status_code == 403
        assert client.post(
            "/api/compliance/circuit-breaker/clear",
            json={"client_id": pf_cid, "operator_id": "ops-lead", "is_human": True, "reason": "ok"},
        ).status_code == 200

        # Analytics
        assert client.get("/api/analytics/performance").status_code == 200
        assert client.get("/api/analytics/baselines").status_code == 200
        assert client.get("/api/analytics/export", params={"format": "json"}).status_code == 200
        csv_exp = client.get("/api/analytics/export", params={"format": "csv"})
        assert csv_exp.status_code == 200 and "strategy,sharpe" in csv_exp.text

        # Files API (multipart upload, list, metadata, preview, edit, replace, download, versions, restore, delete, errors)
        up = client.post(
            "/api/files/upload",
            data={"category": "configs"},
            files={"file": ("risk.yaml", b"max_single_position: 5000\n", "application/x-yaml")},
        )
        assert up.status_code == 200
        fid = up.json()["id"]
        assert client.get("/api/files", params={"category": "configs"}).status_code == 200
        assert client.get(f"/api/files/{fid}").status_code == 200
        assert client.get(f"/api/files/{fid}/preview").status_code == 200
        assert client.put(f"/api/files/{fid}", json={"content": "max_single_position: 4000\n"}).status_code == 200
        assert client.post(
            f"/api/files/{fid}/replace",
            json={"category": "configs", "filename": "risk.yaml", "content": "max_single_position: 3000\n"},
        ).status_code == 200
        dl = client.get(f"/api/files/{fid}/download")
        assert dl.status_code == 200 and b"3000" in dl.content
        assert len(client.get(f"/api/files/{fid}/versions").json()["versions"]) == 3
        assert client.post(f"/api/files/{fid}/restore", json={"version": 1}).json()["version"] == 4
        assert client.delete(f"/api/files/{fid}").status_code == 200

        # File error contracts
        assert client.post("/api/files/upload", json={"category": "configs", "filename": "../evil.yaml", "content": "a: 1"}).status_code == 400
        assert client.post("/api/files/upload", json={"category": "configs", "filename": "big.txt", "content": "x" * 3000}).status_code == 413

        # Settings
        assert client.get("/api/settings").status_code == 200
        assert client.put("/api/settings", json={"execution": {"fee": 0}}).status_code == 200
        assert client.put("/api/settings", json={"execution": {"require_approval": False}}).status_code == 400

        # CORS preflight / header verification
        cors = client.options(
            "/api/health",
            headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "GET"},
        )
        assert cors.status_code == 200 and cors.headers.get("access-control-allow-origin") == "http://localhost:8000"

        # Simulation reset
        assert client.post("/api/simulation/reset", json={"simulation_id": "api-sim"}).status_code == 200

        # Static frontend shell assets load with 200
        assert client.get("/").status_code == 200
        assert client.get("/js/api.js").status_code == 200
        assert client.get("/pages/dashboard.js").status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_every_frontend_api_endpoint_exists_in_openapi():
    import re
    from pathlib import Path
    api_js = Path("frontend/js/api.js").read_text(encoding="utf-8")
    raw_paths = set(re.findall(r'["`](/api/[^"`?]+)', api_js))
    openapi_paths = set(app.openapi()["paths"].keys())
    for raw in raw_paths:
        cleaned = re.sub(r"\$\{[^}]*$", "", raw)
        norm = re.sub(r"\$\{[^}]+\}", "{param}", cleaned)
        pattern = "^" + re.escape(norm).replace(r"\{param\}", r"\{[^}]+\}") + "$"
        assert any(re.match(pattern, op_path) for op_path in openapi_paths), f"Frontend endpoint missing in API: {raw} ({norm})"
