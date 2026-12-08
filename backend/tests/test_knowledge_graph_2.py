import asyncio
import json
import os
import sys
import uuid
from unittest.mock import patch

import httpx
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.security import create_access_token, get_password_hash
from app.database.session import SessionLocal
from app.main import app
from app.models.all_models import (
    APIEndpointRecord,
    BugClassification,
    BugDebtItem,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    Project,
    User,
    UserRole,
)
from app.schemas.all_schemas import KnowledgeGraphResponse
from app.services.code_analysis.analyzer import analyze_repository_files
from tests.test_github_integration import _make_mock_github_transport


def test_analyzer_sqlite_without_semicolon_imports_ml_and_deployments():
    files = {
        "main.py": '''
import sqlite3
from fastapi import FastAPI
from nlp_engine import complete_review_analysis

app = FastAPI()

def init_sqlite_db():
    with sqlite3.connect("reviews.db") as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS reviews_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                review TEXT NOT NULL,
                sentiment VARCHAR(50) NOT NULL,
                confidence REAL NOT NULL
            )
        """)

@app.post("/api/analyze")
def analyze_single(text: str):
    res = complete_review_analysis(text)
    with sqlite3.connect("reviews.db") as conn:
        conn.execute("INSERT INTO reviews_history (review, sentiment, confidence) VALUES (?, ?, ?)", (text, "pos", 0.9))
    return res
''',
        "nlp_engine.py": '''
def complete_review_analysis(text: str):
    return {"sentiment": "positive"}
''',
        "ml_trainer.py": '''
import joblib
def train_models():
    joblib.dump({}, "models/sentiment_lr_model.pkl")
    csv_path = "models/dataset_benchmark.csv"
    return csv_path
''',
        "api/index.py": '''
from main import app
''',
        "vercel.json": json.dumps({
            "rewrites": [{"source": "/(.*)", "destination": "/api/index.py?__route_path__=/$1"}]
        }),
        "requirements.txt": "fastapi\nscikit-learn\njoblib\nvaderSentiment\n",
    }
    tree_paths = list(files.keys()) + [
        "models/sentiment_lr_model.pkl",
        "models/dataset_benchmark.csv",
    ]
    res = analyze_repository_files(files, tree_paths)

    tables = {s["table_name"]: s for s in res["schema_records"]}
    assert "reviews_history" in tables
    assert len(tables["reviews_history"]["columns"]) == 4

    mod_pairs = {(m["source_file"], m["target_file"]) for m in res["module_dependencies"]}
    assert ("main.py", "nlp_engine.py") in mod_pairs
    assert ("api/index.py", "main.py") in mod_pairs

    route = next(r for r in res["api_endpoints"] if r["path"] == "/api/analyze")
    assert "complete_review_analysis" in route["called_functions"]
    assert "reviews_history" in route["writes_tables"]

    model_names = {m["name"] for m in res["ml_models"]}
    assert "sentiment_lr_model.pkl" in model_names
    ds_names = {d["name"] for d in res["datasets"]}
    assert "dataset_benchmark.csv" in ds_names

    comp_keys = {c["key"] for c in res["components"]}
    assert "backend_api" in comp_keys
    assert "nlp_engine" in comp_keys
    assert "ml_pipeline" in comp_keys
    assert "deployment" in comp_keys


def test_knowledge_graph_2_views_inspection_idempotency_and_zero_db_honesty():
    db = SessionLocal()
    owner = User(
        name="Graph Owner",
        email=f"gowner_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.PROJECT_MANAGER.value,
        is_active=True,
    )
    outsider = User(
        name="Graph Outsider",
        email=f"goutsider_{uuid.uuid4().hex[:6]}@example.com",
        password_hash=get_password_hash("StrongPass!123"),
        role=UserRole.TEAM_MEMBER.value,
        is_active=True,
    )
    db.add_all([owner, outsider])
    db.commit()
    db.refresh(owner)
    db.refresh(outsider)

    owner_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(owner.id)})}"}
    outsider_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(outsider.id)})}"}
    project_id = None

    mock_transport = _make_mock_github_transport(page_split=20, total_commits=34)

    class _PatchedClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = mock_transport
            super().__init__(*args, **kwargs)

    async def _run():
        nonlocal project_id
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            p_resp = await client.post(
                "/api/projects",
                json={"name": "KG2 Validation Repo", "description": "Testing KG 2.0"},
                headers=owner_headers,
            )
            assert p_resp.status_code == 201
            project_id = p_resp.json()["id"]

            # Connect repository (mocked transport has NO DB schemas)
            with patch("app.services.sources.github_service.httpx.Client", _PatchedClient):
                c_resp = await client.post(
                    f"/api/sources/project/{project_id}/github/connect",
                    json={"repo_url": "https://github.com/surajsingh4507-del/Smart-Review-Analyzer"},
                    headers=owner_headers,
                )
            assert c_resp.status_code == 200

            # Add an incoming successor with 0 commits BEFORE running Reconstruct AI
            succ_resp = await client.post(
                f"/api/employees/project/{project_id}",
                json={"name": "Zero Commit Successor", "role_title": "Incoming Engineer", "department": "Engineering"},
                headers=owner_headers,
            )
            assert succ_resp.status_code in (200, 201)
            succ_id = succ_resp.json()["id"]

            emps = (await client.get(f"/api/employees/project/{project_id}", headers=owner_headers)).json()
            sarthak = next(e for e in emps if "sarthak" in e["name"].lower())

            # Reconstruct AI should still attribute API endpoints to Sarthak despite 3rd successor employee!
            rec = await client.post(f"/api/employees/{sarthak['id']}/reconstruct", headers=owner_headers)
            assert rec.status_code == 200
            assert len(rec.json()["api_endpoints"]) >= 2

            # Never classify missing dedicated test filenames as CONFIRMED UNRESOLVED bug
            bugs = rec.json()["bugs_and_debt"]
            assert not any(
                b["classification"] == BugClassification.CONFIRMED_UNRESOLVED.value
                and "automated test coverage" in b["title"].lower()
                for b in bugs
            )

            # Initiate handover
            ho_resp = await client.post(
                f"/api/employees/{sarthak['id']}/handover/initiate",
                json={"successor_id": succ_id, "notes": "Handover NLP + API"},
                headers=owner_headers,
            )
            assert ho_resp.status_code == 200

            # Verify all 8 views serialize cleanly
            for view_name in ("overview", "architecture", "contributors", "apis", "database", "risks", "handover", "timeline"):
                g_resp = await client.get(f"/api/projects/{project_id}/graph?view={view_name}", headers=owner_headers)
                assert g_resp.status_code == 200, f"View {view_name} failed: {g_resp.text}"
                parsed = KnowledgeGraphResponse.model_validate(g_resp.json())
                if view_name == "database":
                    # Must NOT fabricate database tables when repo has none
                    assert not any(n.type in ("database", "database_table") for n in parsed.nodes)
                    assert parsed.coverage.get("database_notice")
                if view_name == "apis":
                    assert any(n.type == "api_endpoint" for n in parsed.nodes)
                if view_name == "handover":
                    assert any(n.type == "handover" for n in parsed.nodes)
                    assert any(n.type == "successor" for n in parsed.nodes)

            # Verify repeated rebuild is strictly idempotent (zero duplicates)
            r1 = (await client.post(f"/api/projects/{project_id}/graph/rebuild", headers=owner_headers)).json()
            r2 = (await client.post(f"/api/projects/{project_id}/graph/rebuild", headers=owner_headers)).json()
            assert r1["nodes_count"] == r2["nodes_count"]
            assert r1["edges_count"] == r2["edges_count"]

            # Node inspection endpoint returns neighborhood
            overview_nodes = (await client.get(f"/api/projects/{project_id}/graph?view=overview", headers=owner_headers)).json()["nodes"]
            proj_node = next(n for n in overview_nodes if n["type"] == "project")
            det_resp = await client.get(f"/api/projects/{project_id}/graph/nodes/{proj_node['id']}", headers=owner_headers)
            assert det_resp.status_code == 200
            assert det_resp.json()["id"] == proj_node["id"]
            assert len(det_resp.json()["outgoing"]) + len(det_resp.json()["incoming"]) >= 1

            # Project isolation enforced
            assert (await client.get(f"/api/projects/{project_id}/graph", headers=outsider_headers)).status_code == 403
            assert (await client.post(f"/api/projects/{project_id}/graph/rebuild", headers=outsider_headers)).status_code == 403
            assert (await client.get(f"/api/projects/{project_id}/graph/nodes/{proj_node['id']}", headers=outsider_headers)).status_code == 403

    try:
        asyncio.run(_run())
    finally:
        db_cleanup = SessionLocal()
        try:
            if project_id:
                p = db_cleanup.query(Project).filter(Project.id == project_id).first()
                if p:
                    db_cleanup.delete(p)
            for uid in (owner.id, outsider.id):
                u = db_cleanup.query(User).filter(User.id == uid).first()
                if u:
                    db_cleanup.delete(u)
            db_cleanup.commit()
        finally:
            db_cleanup.close()
