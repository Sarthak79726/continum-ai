import os
import sys
import subprocess
import tempfile
import sqlite3
import asyncio
from unittest.mock import patch, MagicMock
import pytest
import httpx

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


def test_low_memory_mode_embeddings_dimension():
    from app.core import config as cfg_module
    original = cfg_module.settings.LOW_MEMORY_MODE
    try:
        cfg_module.settings.LOW_MEMORY_MODE = True
        emb = ContinuumEmbeddingFunction()
        vectors = emb(["FastAPI JWT authentication and Neon PostgreSQL migration"])
        assert len(vectors) == 1
        assert len(vectors[0]) == 384
        assert any(v != 0.0 for v in vectors[0])
    finally:
        cfg_module.settings.LOW_MEMORY_MODE = original


def test_qdrant_vector_store_http_contract():
    store = QdrantVectorStore(url="https://example-qdrant.cloud.qdrant.io:6333", api_key="test-key")

    mock_client = MagicMock()
    mock_404 = MagicMock(status_code=404)
    mock_200_ok = MagicMock(status_code=200)
    mock_200_ok.raise_for_status = MagicMock()
    mock_search_res = MagicMock(status_code=200)
    mock_search_res.raise_for_status = MagicMock()
    mock_search_res.json.return_value = {
        "result": [
            {
                "id": "uuid-1",
                "score": 0.91,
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

    mock_client.get.return_value = mock_404
    mock_client.put.return_value = mock_200_ok
    mock_client.post.return_value = mock_search_res
    mock_client.delete.return_value = mock_200_ok

    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_client

        with patch.object(store, "embedding_fn", return_value=[[0.1] * 384]):
            store.add_chunks(1, [{
                "id": "42",
                "text": "JWT auth completed",
                "document_id": 7,
                "filename": "overview.pdf",
                "page_number": 1,
                "chunk_index": 0,
            }])
            hits = store.search(1, "JWT auth", n_results=3)
            assert len(hits) == 1
            assert hits[0]["chunk_id"] == "42"
            assert hits[0]["score"] == 0.91

            store.delete_document_chunks(1, 7)
            store.delete_project_collection(1)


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

        # Also validate PostgreSQL DDL generation in offline mode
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


def test_health_and_cors_endpoints_via_asgi():
    from app.main import app

    async def _run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver"
        ) as client:
            res_health = await client.get("/api/health")
            assert res_health.status_code == 200
            body = res_health.json()
            assert body["status"] == "healthy"
            assert body["database"] == "connected"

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
