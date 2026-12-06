import json
import os
import sys
import subprocess
import tempfile
import sqlite3
import asyncio
import uuid
from unittest.mock import patch, MagicMock
import numpy as np
import pytest
import httpx
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import Settings
from app.services.vector_store.qdrant_service import QdrantVectorStore
from app.services.embeddings.embedding_service import ContinuumEmbeddingFunction


def test_database_url_normalization_for_neon_postgres():
    s_legacy = Settings(DATABASE_URL="postgres://user:pass@ep-cool.us-west-2.aws.neon.tech/neondb?sslmode=require")
    assert s_legacy.DATABASE_URL.startswith("postgresql+psycopg2://")
    assert "sslmode=require" in s_legacy.DATABASE_URL

    s_pg = Settings(DATABASE_URL="postgresql://user:pass@ep-cool.us-west-2.aws.neon.tech/neondb?sslmode=require")
    assert s_pg.DATABASE_URL.startswith("postgresql+psycopg2://")

    s_sqlite = Settings(DATABASE_URL="sqlite:///./continuum_ai.db")
    assert s_sqlite.DATABASE_URL == "sqlite:///./continuum_ai.db"


def test_frontend_url_and_cors_security_rules():
    s = Settings(
        ENVIRONMENT="staging",
        JWT_SECRET_KEY="a" * 64,
        FRONTEND_URL="https://continuum-ai.vercel.app/",
        CORS_ORIGINS=["http://localhost:5173"],
        CORS_ORIGIN_REGEX=r"^https://continuum-ai-[a-z0-9-]+\.vercel\.app$"
    )
    s.validate_production_security()
    assert "https://continuum-ai.vercel.app" in s.CORS_ORIGINS

    bad_regex = Settings(
        ENVIRONMENT="production",
        JWT_SECRET_KEY="a" * 64,
        CORS_ORIGINS=["https://continuum-ai.vercel.app"],
        CORS_ORIGIN_REGEX=".*"
    )
    with pytest.raises(RuntimeError):
        bad_regex.validate_production_security()


def test_low_memory_mode_skips_pytorch_and_returns_valid_vectors():
    from app.core import config as cfg_module
    original = cfg_module.settings.LOW_MEMORY_MODE
    try:
        cfg_module.settings.LOW_MEMORY_MODE = True
        emb = ContinuumEmbeddingFunction()
        assert emb._get_model() is None
        vectors = emb.embed_texts(["FastAPI JWT authentication and Neon PostgreSQL migration"])
        assert len(vectors) == 1
        assert len(vectors[0]) == 384
        assert all(type(v) is float for v in vectors[0])
        assert any(v != 0.0 for v in vectors[0])
    finally:
        cfg_module.settings.LOW_MEMORY_MODE = original


def test_qdrant_numpy_ndarray_serialization_upsert_and_search():
    """
    Regression test for:
    'Object of type ndarray is not JSON serializable'
    Simulates ChromaDB / SentenceTransformers returning np.ndarray and np.float32/int64 scalars,
    and enforces real json.dumps() validation on every REST request body.
    """
    store = QdrantVectorStore(url="https://example-qdrant.cloud.qdrant.io:6333", api_key="test-key")

    # Simulate real Chroma EmbeddingFunction wrapping that returns list[np.ndarray(float32)]
    np_vec = np.linspace(-0.5, 0.5, 384, dtype=np.float32)
    np_query = np.linspace(0.1, 0.9, 384, dtype=np.float32)

    recorded_bodies = []

    def fake_request(method, url, headers=None, **kwargs):
        if "json" in kwargs and kwargs["json"] is not None:
            # Must not raise TypeError: Object of type ndarray is not JSON serializable
            serialized = json.dumps(kwargs["json"])
            recorded_bodies.append((method, url, json.loads(serialized)))

        if method == "GET" and url.endswith("/collections/continuum_proj_1"):
            return MagicMock(status_code=404)
        if method == "POST" and url.endswith("/points/search"):
            res = MagicMock(status_code=200)
            res.raise_for_status = MagicMock()
            res.json.return_value = {
                "result": [
                    {
                        "id": "uuid-1",
                        "score": 0.94,
                        "payload": {
                            "chunk_id": "42",
                            "text": "JWT auth completed",
                            "document_id": 7,
                            "filename": "overview.pdf",
                            "page_number": 1,
                            "chunk_index": 0,
                            "project_id": 1,
                        },
                    }
                ]
            }
            return res

        ok = MagicMock(status_code=200)
        ok.raise_for_status = MagicMock()
        return ok

    mock_client = MagicMock()
    mock_client.request.side_effect = fake_request

    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_client

        # Force embedding_fn to return genuine numpy.ndarray (reproducing Render bug)
        store.embedding_fn = lambda texts: [np_vec for _ in texts]
        store.add_chunks(1, [{
            "id": np.int64(42),
            "text": "JWT auth completed",
            "document_id": np.int64(7),
            "filename": "overview.pdf",
            "page_number": np.int64(1),
            "chunk_index": np.int64(0),
        }])

        store.embedding_fn = lambda texts: [np_query for _ in texts]
        hits = store.search(1, "JWT auth", n_results=3, where_filter={"document_id": np.int64(7)})
        assert len(hits) == 1
        assert hits[0]["chunk_id"] == "42"
        assert hits[0]["score"] == 0.94

        store.delete_document_chunks(1, 7)
        store.delete_project_collection(1)

    upsert_calls = [b for m, u, b in recorded_bodies if m == "PUT" and "/points" in u]
    assert len(upsert_calls) == 1
    assert isinstance(upsert_calls[0]["points"][0]["vector"], list)
    assert len(upsert_calls[0]["points"][0]["vector"]) == 384

    search_calls = [b for m, u, b in recorded_bodies if m == "POST" and "/points/search" in u]
    assert len(search_calls) == 1
    assert isinstance(search_calls[0]["vector"], list)
    assert len(search_calls[0]["vector"]) == 384


def test_qdrant_vector_validation_rejects_bad_dims_and_nan():
    store = QdrantVectorStore(url="https://example-qdrant.cloud.qdrant.io:6333", api_key="test-key")
    with pytest.raises(ValueError, match="dimension mismatch"):
        store._normalize_vector(np.zeros(128, dtype=np.float32))

    bad_vec = np.zeros(384, dtype=np.float32)
    bad_vec[5] = np.nan
    with pytest.raises(ValueError, match="Non-finite"):
        store._normalize_vector(bad_vec)


def test_alembic_fresh_database_and_postgres_sql_generation():
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    with tempfile.TemporaryDirectory() as tmpdir:
        fresh_db = os.path.join(tmpdir, "fresh_test.db").replace("\\", "/")
        env = os.environ.copy()
        env["DATABASE_URL"] = f"sqlite:///{fresh_db}"

        res = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, f"Alembic upgrade failed: {res.stderr}"

        conn = sqlite3.connect(fresh_db)
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        conn.close()
        for expected in [
            "users", "projects", "documents", "document_chunks",
            "handover_reports", "employee_profiles", "user_sessions",
            "login_attempts", "password_reset_tokens"
        ]:
            assert expected in tables, f"Missing migrated table: {expected}"

        # Validate PostgreSQL DDL generation in offline mode
        env_pg = os.environ.copy()
        env_pg["DATABASE_URL"] = "postgresql+psycopg2://user:pass@localhost:5432/neondb"
        res_sql = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
            cwd=repo_root,
            env=env_pg,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res_sql.returncode == 0, f"Postgres SQL gen failed: {res_sql.stderr}"
        assert "CREATE TABLE users" in res_sql.stdout
        assert "CREATE TABLE user_sessions" in res_sql.stdout


def test_health_liveness_readiness_and_degraded_503():
    from app.main import app, vector_store

    async def _run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver"
        ) as client:
            # 1. Liveness endpoint
            res_live = await client.get("/api/health/live")
            assert res_live.status_code == 200
            assert res_live.json()["status"] == "alive"

            # 2. Readiness endpoint when dependencies healthy
            with patch.object(vector_store, "health_check", return_value=(True, "connected")):
                res_ready = await client.get("/api/health")
                assert res_ready.status_code == 200
                body = res_ready.json()
                assert body["status"] == "healthy"
                assert body["readiness"] == "ready"
                assert body["dependencies"]["database"]["status"] == "ready"

            # 3. Readiness endpoint must return 503 when vector store / DB is unavailable
            with patch.object(vector_store, "health_check", return_value=(False, "ConnectTimeout")):
                res_unhealthy = await client.get("/api/health")
                assert res_unhealthy.status_code == 503
                assert res_unhealthy.json()["status"] == "unhealthy"
                assert res_unhealthy.json()["readiness"] == "not_ready"

            # 4. CORS preflight
            res_cors = await client.options(
                "/api/health",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert res_cors.status_code in (200, 204)
            assert res_cors.headers.get("access-control-allow-origin") == "http://localhost:5173"

    asyncio.run(_run())


def test_demo_account_cannot_access_private_user_projects():
    from app.database.session import SessionLocal
    from app.models.all_models import User, UserRole, Project
    from app.core.security import get_password_hash
    from app.core.dependencies import check_project_access
    from app.api.projects import list_projects

    db = SessionLocal()
    private_user = None
    private_project = None
    try:
        demo_user = db.query(User).filter(User.email == "demo@continuum.ai").first()
        if not demo_user:
            demo_user = User(
                name="Continuum Demo Admin",
                email="demo@continuum.ai",
                password_hash=get_password_hash("password123"),
                role=UserRole.ADMIN.value,
                is_active=True,
            )
            db.add(demo_user)
            db.commit()
            db.refresh(demo_user)

        private_user = User(
            name="Private Owner",
            email=f"private_{uuid.uuid4().hex[:6]}@continuum.ai",
            password_hash=get_password_hash("PrivatePass2026!"),
            role=UserRole.PROJECT_MANAGER.value,
            is_active=True,
        )
        db.add(private_user)
        db.commit()
        db.refresh(private_user)

        private_project = Project(
            name=f"Secret Acquisition {uuid.uuid4().hex[:6]}",
            description="Strictly confidential project",
            owner_id=private_user.id,
            status="active",
            is_demo=False,
        )
        db.add(private_project)
        db.commit()
        db.refresh(private_project)

        with pytest.raises(HTTPException) as exc:
            check_project_access(private_project.id, demo_user, db)
        assert exc.value.status_code == 403

        demo_visible_ids = {p.id for p in list_projects(db=db, current_user=demo_user)}
        assert private_project.id not in demo_visible_ids
    finally:
        if private_project is not None:
            db.delete(private_project)
        if private_user is not None:
            db.delete(private_user)
        db.commit()
        db.close()
