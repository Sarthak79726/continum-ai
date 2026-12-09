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


def test_qdrant_url_and_api_key_sanitization_and_health_headers():
    # Surrounding quotes, Bearer prefix, and trailing /collections must be stripped cleanly
    s = Settings(
        VECTOR_STORE_PROVIDER="qdrant",
        QDRANT_URL=' "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections/" ',
        QDRANT_API_KEY=' "Bearer my-secret-qdrant-key-123" ',
    )
    assert s.QDRANT_URL == "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333"
    assert s.QDRANT_API_KEY == "my-secret-qdrant-key-123"

    store = QdrantVectorStore(
        url=' "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/" ',
        api_key=' "Bearer test-qdrant-key" ',
    )
    assert store.base_url == "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333"
    assert store.api_key == "test-qdrant-key"

    captured_headers = []

    def fake_get(method, url, headers=None, **kwargs):
        captured_headers.append((method, url, dict(headers or {})))
        res = MagicMock(status_code=200)
        res.json.return_value = {"status": "ok", "result": {"collections": []}}
        return res

    mock_client = MagicMock()
    mock_client.request.side_effect = fake_get

    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_client
        ok, detail = store.health_check()

    assert ok is True
    assert detail == "connected"
    assert len(captured_headers) == 1
    method, url, hdrs = captured_headers[0]
    assert method == "GET"
    assert url == "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections"
    assert hdrs.get("api-key") == "test-qdrant-key"
    assert "Content-Type" not in hdrs


def test_qdrant_health_check_rejects_403_404_and_verifies_collection_permissions():
    store = QdrantVectorStore(
        url="https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333",
        api_key="super-secret-qdrant-api-key",
    )

    # Case 1: HTTP 403 must return False and redact API key from diagnostic output
    def fake_403(method, url, headers=None, **kwargs):
        res = MagicMock(
            status_code=403,
            text='{"status":{"error":"Forbidden for super-secret-qdrant-api-key"}}',
        )
        res.json.return_value = {
            "status": {"error": "Forbidden for super-secret-qdrant-api-key"}
        }
        return res

    mock_403 = MagicMock()
    mock_403.request.side_effect = fake_403
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_403
        ok, detail = store.health_check()
    assert ok is False
    assert "HTTP 403" in detail
    assert "super-secret-qdrant-api-key" not in detail
    assert "[REDACTED]" in detail

    # Case 2: HTTP 404 must NEVER be treated as operational readiness
    mock_404 = MagicMock()
    mock_404.request.return_value = MagicMock(status_code=404, text='{"status":{"error":"Not found"}}')
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_404
        ok_404, detail_404 = store.health_check()
    assert ok_404 is False
    assert "HTTP 404" in detail_404

    # Case 3: Discovered collection permission check uses non-destructive POST /points/count (no hardcoded ID)
    calls = []

    def fake_discovered_col(method, url, headers=None, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        if method == "GET" and url.endswith("/collections"):
            r = MagicMock(status_code=200)
            r.json.return_value = {
                "status": "ok",
                "result": {"collections": [{"name": "continuum_proj_99"}]},
            }
            return r
        if method == "POST" and url.endswith("/collections/continuum_proj_99/points/count"):
            r = MagicMock(status_code=200)
            r.json.return_value = {"status": "ok", "result": {"count": 12}}
            return r
        return MagicMock(status_code=403, text="Forbidden")

    mock_col = MagicMock()
    mock_col.request.side_effect = fake_discovered_col
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_col
        ok_col, detail_col = store.health_check()
    assert ok_col is True
    assert detail_col == "connected"
    assert calls[1] == (
        "POST",
        "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections/continuum_proj_99/points/count",
        {"exact": False},
    )

    # Case 4: If /collections returns 200 but collection points/count returns 403 -> False
    def fake_col_denied(method, url, headers=None, **kwargs):
        if method == "GET" and url.endswith("/collections"):
            r = MagicMock(status_code=200)
            r.json.return_value = {
                "status": "ok",
                "result": {"collections": [{"name": "continuum_proj_99"}]},
            }
            return r
        r = MagicMock(status_code=403, text='{"status":{"error":"Collection read denied"}}')
        r.json.return_value = {"status": {"error": "Collection read denied"}}
        return r

    mock_denied = MagicMock()
    mock_denied.request.side_effect = fake_col_denied
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_denied
        ok_denied, detail_denied = store.health_check()
    assert ok_denied is False
    assert "Collection permission check HTTP 403" in detail_denied


def test_qdrant_redirects_restricted_to_trusted_origin_and_no_https_downgrade():
    store = QdrantVectorStore(
        url="https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333",
        api_key="super-secret-qdrant-api-key",
    )

    # 1. Cross-host redirect must be blocked (api-key never sent to evil.example.com)
    sent_urls = []

    def fake_cross_host(method, url, headers=None, **kwargs):
        sent_urls.append(url)
        return MagicMock(
            status_code=302,
            headers={"Location": "https://evil.example.com:6333/collections"},
        )

    mock_cross = MagicMock()
    mock_cross.request.side_effect = fake_cross_host
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_cross
        ok, detail = store.health_check()
    assert ok is False
    assert "Blocked untrusted" in detail
    assert sent_urls == ["https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections"]

    # 2. HTTPS -> HTTP downgrade redirect on same host must be blocked
    downgrade_urls = []

    def fake_downgrade(method, url, headers=None, **kwargs):
        downgrade_urls.append(url)
        return MagicMock(
            status_code=301,
            headers={"Location": "http://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections"},
        )

    mock_down = MagicMock()
    mock_down.request.side_effect = fake_downgrade
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_down
        ok_down, detail_down = store.health_check()
    assert ok_down is False
    assert "Blocked untrusted" in detail_down
    assert downgrade_urls == ["https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections"]

    # 3. Same-origin HTTPS redirect (e.g. trailing slash path normalization) succeeds
    same_origin_urls = []

    def fake_same_origin(method, url, headers=None, **kwargs):
        same_origin_urls.append(url)
        if len(same_origin_urls) == 1:
            return MagicMock(
                status_code=308,
                headers={"Location": "https://cluster-abc.us-east4-0.gcp.cloud.qdrant.io:6333/collections/"},
            )
        r = MagicMock(status_code=200)
        r.json.return_value = {"status": "ok", "result": {"collections": []}}
        return r

    mock_same = MagicMock()
    mock_same.request.side_effect = fake_same_origin
    with patch("app.services.vector_store.qdrant_service.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_same
        ok_same, detail_same = store.health_check()
    assert ok_same is True
    assert detail_same == "connected"
    assert len(same_origin_urls) == 2


def test_production_cors_preflight_and_liveness_without_auth_or_ai_load():
    import subprocess
    from app.main import app, vector_store
    from app.core.config import Settings

    # 1. Default CORS_ORIGINS includes the production Vercel domain without needing manual duplication
    default_settings = Settings()
    assert "https://continum-ai-phi.vercel.app" in default_settings.CORS_ORIGINS

    # 2. Fresh subprocess import of app.main must NOT eagerly import torch/sentence_transformers/chromadb
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; sys.path.insert(0, 'backend'); "
                "import app.main; "
                "loaded = [m for m in ('torch','sentence_transformers','chromadb','pandas','reportlab') if m in sys.modules]; "
                "print(','.join(loaded))"
            ),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.strip() == "", f"Unexpected eager heavy imports on startup: {probe.stdout.strip()}"

    # 3. Verify /api/health/live + /health require no auth, /api/health reports auth_ready when Qdrant down,
    #    and OPTIONS preflight from https://continum-ai-phi.vercel.app succeeds.
    async def _run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            live = await client.get("/api/health/live")
            assert live.status_code == 200
            assert live.json()["status"] == "alive"
            assert live.json()["auth_ready"] is True

            root_health = await client.get("/health")
            assert root_health.status_code == 200
            assert root_health.json()["liveness"] == "alive"

            with patch.object(vector_store, "health_check", return_value=(False, "Qdrant sleeping")):
                degraded = await client.get("/api/health")
                assert degraded.status_code == 503
                body = degraded.json()
                assert body["liveness"] == "alive"
                assert body["auth_ready"] is True
                assert body["dependencies"]["database"]["status"] == "ready"

            preflight = await client.options(
                "/api/auth/login",
                headers={
                    "Origin": "https://continum-ai-phi.vercel.app",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,authorization",
                },
            )
            assert preflight.status_code in (200, 204)
            assert preflight.headers.get("access-control-allow-origin") == "https://continum-ai-phi.vercel.app"

    asyncio.run(_run())



