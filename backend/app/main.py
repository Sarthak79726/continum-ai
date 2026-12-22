import logging
import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse
from fastapi import FastAPI, Request
from fastapi.exceptions import ResponseValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.core.config import settings
from app.database.session import engine, Base, SessionLocal
from app.core.security import get_password_hash
from app.models.all_models import AuditLog, User, UserRole, Project
from app.services.vector_store.chroma_service import vector_store

# Import API Routers
from app.api.auth import router as auth_router
from app.api.projects import router as projects_router
from app.api.documents import router as documents_router
from app.api.analysis import router as analysis_router
from app.api.knowledge import router as knowledge_router
from app.api.evidence import router as evidence_router
from app.api.tasks import router as tasks_router
from app.api.graph import router as graph_router
from app.api.handovers import router as handovers_router
from app.api.reviews import router as reviews_router
from app.api.team import router as team_router
from app.api.analytics import router as analytics_router
from app.api.demo import router as demo_router
from app.api.settings import router as settings_router
from app.api.employees import router as employees_router
from app.api.sources import router as sources_router
from app.api.conflicts import router as conflicts_router
from app.api.ask_ai import router as ask_ai_router
from app.api.jobs import router as jobs_router
from app.api.search import router as search_router
from app.services.job_runner import recover_stale_jobs_on_startup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("continuum.startup")

_seed_lock = threading.Lock()
_startup_state = {
    "security": "pending",
    "schema": "pending",
    "demo_admin": "pending",
    "background_seed": "pending",
}


def ensure_demo_admin_user(force: bool = False) -> None:
    """Fast, idempotent single-row check ensuring demo@continuum.ai exists only when AUTO_SEED_DEMO is enabled or forced in tests."""
    if not force and not settings.AUTO_SEED_DEMO:
        _startup_state["demo_admin"] = "disabled"
        return

    db = SessionLocal()
    try:
        admin_user = db.query(User).filter(User.email == "demo@continuum.ai").first()
        if not admin_user:
            admin_user = User(
                name="Continuum Demo Admin",
                email="demo@continuum.ai",
                password_hash=get_password_hash("password123"),
                role=UserRole.ADMIN.value,
                is_active=True,
            )
            db.add(admin_user)
            db.commit()
        _startup_state["demo_admin"] = "ready"
    except Exception as exc:
        _startup_state["demo_admin"] = f"error:{type(exc).__name__}"
        logger.warning(f"Demo user bootstrap notice: {type(exc).__name__}")
    finally:
        db.close()


def _run_background_demo_seed(force: bool = False) -> None:
    """
    Runs non-essential sample project ingestion and vector indexing in a background thread
    AFTER Uvicorn binds the listening port, preventing cloud port-scan timeouts.
    """
    if not force and not settings.AUTO_SEED_DEMO:
        _startup_state["background_seed"] = "disabled"
        return

    if not _seed_lock.acquire(blocking=False):
        return

    db = SessionLocal()
    try:
        _startup_state["background_seed"] = "running"
        if db.query(Project).count() > 0:
            _startup_state["background_seed"] = "skipped_existing_data"
            logger.info("[Background Seed] Existing projects found; preserving database state.")
            return

        last_demo_load = (
            db.query(AuditLog)
            .filter(AuditLog.action == "DEMO_DATASET_LOADED")
            .order_by(AuditLog.id.desc())
            .first()
        )
        last_demo_purge = (
            db.query(AuditLog)
            .filter(AuditLog.action.in_(["DEMO_DATASET_PURGED", "DEMO_PROJECT_DELETED"]))
            .order_by(AuditLog.id.desc())
            .first()
        )
        if last_demo_purge and (not last_demo_load or last_demo_purge.id > last_demo_load.id):
            _startup_state["background_seed"] = "skipped_previously_deleted"
            logger.info("[Background Seed] Demo dataset was explicitly deleted/purged; auto-reseed suppressed.")
            return

        admin_user = db.query(User).filter(User.email == "demo@continuum.ai").first()
        if not admin_user:
            ensure_demo_admin_user()
            admin_user = db.query(User).filter(User.email == "demo@continuum.ai").first()

        if admin_user:
            from app.services.sample_data.generator import load_sample_dataset
            logger.info("[Background Seed] Initializing Smart Campus demonstration project...")
            load_sample_dataset(db, admin_user)
            _startup_state["background_seed"] = "completed"
            logger.info("[Background Seed] Smart Campus demonstration project initialized.")
        else:
            _startup_state["background_seed"] = "skipped_no_demo_user"
    except Exception as exc:
        _startup_state["background_seed"] = f"error:{type(exc).__name__}"
        logger.warning(f"[Background Seed] Failed safely: {type(exc).__name__}")
    finally:
        db.close()
        _seed_lock.release()


def _run_background_startup_tasks() -> None:
    """
    Runs schema verification (when Alembic hasn't already stamped schema),
    stale job recovery, demo admin check, and sample dataset bootstrap asynchronously
    so Uvicorn binds $PORT and serves /api/health/live immediately on cold start.
    """
    try:
        from sqlalchemy import inspect as sa_inspect
        inspector = sa_inspect(engine)
        existing_tables = set(inspector.get_table_names())
        if (
            "alembic_version" in existing_tables
            and "users" in existing_tables
            and "background_jobs" in existing_tables
            and "platform_settings" in existing_tables
            and "github_app_installations" in existing_tables
        ):
            _startup_state["schema"] = "ready_migrated"
        else:
            Base.metadata.create_all(bind=engine)
            _startup_state["schema"] = "ready"
    except Exception as exc:
        _startup_state["schema"] = f"error:{type(exc).__name__}"
        logger.error(f"[Startup Schema] Database schema verification error: {type(exc).__name__}")

    try:
        recover_stale_jobs_on_startup()
    except Exception as exc:
        logger.debug(f"[Startup Jobs] Cleanup skipped: {type(exc).__name__}")

    ensure_demo_admin_user()
    _run_background_demo_seed()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("[Startup 1/3] Validating environment and security configuration...")
    settings.validate_production_security()
    _startup_state["security"] = "ready"

    logger.info("[Startup 2/3] Launching non-blocking schema & demo bootstrap thread...")
    if settings.ENVIRONMENT.lower() in ("staging", "production"):
        boot_thread = threading.Thread(target=_run_background_startup_tasks, name="continuum-boot", daemon=True)
        boot_thread.start()
    else:
        # In local development / test suites, run synchronously so test DB & demo user are immediately ready
        try:
            Base.metadata.create_all(bind=engine)
            from sqlalchemy import inspect as sa_inspect
            insp = sa_inspect(engine)
            if "source_connections" in insp.get_table_names():
                sc_cols = {c["name"] for c in insp.get_columns("source_connections")}
                with engine.begin() as conn:
                    if "installation_id" not in sc_cols:
                        conn.execute(text("ALTER TABLE source_connections ADD COLUMN installation_id INTEGER"))
                    if "auth_method" not in sc_cols:
                        conn.execute(text("ALTER TABLE source_connections ADD COLUMN auth_method VARCHAR(32) NOT NULL DEFAULT 'public'"))
                    if "retention_policy" not in sc_cols:
                        conn.execute(text("ALTER TABLE source_connections ADD COLUMN retention_policy VARCHAR(40) NOT NULL DEFAULT 'preserve_snapshots'"))
            _startup_state["schema"] = "ready"
        except Exception as exc:
            _startup_state["schema"] = f"error:{type(exc).__name__}"
            logger.error(f"[Startup Schema] Database schema verification error: {type(exc).__name__}")
        recover_stale_jobs_on_startup()
        ensure_demo_admin_user()
        if settings.AUTO_SEED_DEMO:
            seed_thread = threading.Thread(target=_run_background_demo_seed, name="continuum-demo-seed", daemon=True)
            seed_thread.start()
        else:
            _startup_state["background_seed"] = "disabled"

    parsed_qdrant = urlparse(settings.QDRANT_URL) if settings.QDRANT_URL else None
    qdrant_host = f"{parsed_qdrant.scheme}://{parsed_qdrant.netloc}" if parsed_qdrant and parsed_qdrant.netloc else "not_configured"
    logger.info(
        "[Startup 3/3 Summary] env=%s db=%s vector_provider=%s qdrant_endpoint=%s qdrant_key_set=%s(len=%d) low_memory_mode=%s",
        settings.ENVIRONMENT,
        "postgresql" if settings.DATABASE_URL.startswith("postgresql") else "sqlite",
        settings.VECTOR_STORE_PROVIDER,
        qdrant_host,
        bool(settings.QDRANT_API_KEY),
        len(settings.QDRANT_API_KEY or ""),
        settings.LOW_MEMORY_MODE,
    )
    logger.info("[Startup Complete] FastAPI ready; Uvicorn binding port...")
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Intelligent Knowledge Handover & Project Continuity Platform",
    lifespan=lifespan,
)

# Security Headers Pure ASGI Middleware
SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"x-xss-protection", b"1; mode=block"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"content-security-policy", b"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' http: https:;"),
]


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(SECURITY_HEADERS)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=800)

# CORS Configuration with strict origin allowlist
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX.strip() or None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)


@app.exception_handler(ResponseValidationError)
async def response_validation_exception_handler(request: Request, exc: ResponseValidationError):
    safe_fields = [
        {
            "field": ".".join(str(p) for p in err.get("loc", ())),
            "type": err.get("type", "validation_error"),
        }
        for err in exc.errors()
    ]
    logger.error(
        "ResponseValidationError on %s %s: %s",
        request.method,
        request.url.path,
        safe_fields,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Response schema validation error."},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception on {request.method} {request.url.path}: {type(exc).__name__}")
    if settings.ENVIRONMENT.lower() in ["production", "staging"]:
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred."}
        )
    return JSONResponse(
        status_code=500,
        content={"detail": str(exc)}
    )


# Mount Routes under /api
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(projects_router, prefix=settings.API_V1_STR)
app.include_router(documents_router, prefix=settings.API_V1_STR)
app.include_router(analysis_router, prefix=settings.API_V1_STR)
app.include_router(knowledge_router, prefix=settings.API_V1_STR)
app.include_router(evidence_router, prefix=settings.API_V1_STR)
app.include_router(tasks_router, prefix=settings.API_V1_STR)
app.include_router(graph_router, prefix=settings.API_V1_STR)
app.include_router(handovers_router, prefix=settings.API_V1_STR)
app.include_router(reviews_router, prefix=settings.API_V1_STR)
app.include_router(team_router, prefix=settings.API_V1_STR)
app.include_router(analytics_router, prefix=settings.API_V1_STR)
app.include_router(demo_router, prefix=settings.API_V1_STR)
app.include_router(settings_router, prefix=settings.API_V1_STR)
app.include_router(employees_router, prefix=settings.API_V1_STR)
app.include_router(sources_router, prefix=settings.API_V1_STR)
app.include_router(conflicts_router, prefix=settings.API_V1_STR)
app.include_router(ask_ai_router, prefix=settings.API_V1_STR)
app.include_router(jobs_router, prefix=settings.API_V1_STR)
app.include_router(search_router, prefix=settings.API_V1_STR)


@app.get("/api/health/live")
@app.get("/health")
def liveness_check():
    """Lightweight process liveness probe (no auth, DB, Qdrant, or AI model initialization)."""
    return {
        "status": "alive",
        "liveness": "alive",
        "auth_ready": True,
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "startup": dict(_startup_state),
    }


@app.get("/api/health")
@app.get("/api/health/ready")
def readiness_health_check():
    """
    Readiness and dependency health check.
    Returns HTTP 200 only when critical dependencies (database and configured vector store) are reachable.
    Returns HTTP 503 if any critical dependency is unavailable, while reporting auth_ready independently.
    """
    db_backend = "postgresql" if settings.DATABASE_URL.startswith("postgresql") else "sqlite"
    db_ready = False
    db_detail = "unknown"
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ready = True
        db_detail = "connected"
    except Exception as exc:
        db_detail = f"unavailable:{type(exc).__name__}"

    vector_provider = settings.VECTOR_STORE_PROVIDER.lower().strip()
    vector_ready, vector_detail = vector_store.health_check()

    # Database is always critical; Qdrant is critical when configured as provider
    all_ready = db_ready and (vector_ready if vector_provider in ("qdrant", "chroma") else True)

    if not all_ready:
        logger.warning(
            "[Health Check 503] db_ready=%s (%s) | vector_ready=%s (%s, provider=%s)",
            db_ready,
            db_detail,
            vector_ready,
            vector_detail,
            vector_provider,
        )

    payload = {
        "status": "healthy" if all_ready else "unhealthy",
        "liveness": "alive",
        "readiness": "ready" if all_ready else "not_ready",
        "auth_ready": db_ready,
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "low_memory_mode": settings.LOW_MEMORY_MODE,
        "dependencies": {
            "database": {
                "status": "ready" if db_ready else "unavailable",
                "backend": db_backend,
                "detail": db_detail,
            },
            "vector_store": {
                "status": "ready" if vector_ready else "unavailable",
                "provider": vector_provider,
                "detail": vector_detail,
            },
        },
        "startup": dict(_startup_state),
    }

    if not all_ready:
        return JSONResponse(status_code=503, content=payload)
    return payload


# Serve frontend static assets if built in container
frontend_dist = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../frontend/dist"))
if os.path.exists(frontend_dist):
    assets_dir = os.path.join(frontend_dist, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api"):
            return JSONResponse(status_code=404, content={"detail": "API endpoint not found"})
        target_file = os.path.abspath(os.path.join(frontend_dist, full_path))
        if os.path.commonpath([frontend_dist, target_file]) == frontend_dist and os.path.isfile(target_file):
            return FileResponse(target_file)
        return FileResponse(os.path.join(frontend_dist, "index.html"))
else:
    @app.get("/")
    async def api_root():
        return {
            "service": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "status": "running",
            "health": "/api/health",
            "liveness": "/api/health/live",
            "docs": "/docs",
        }
