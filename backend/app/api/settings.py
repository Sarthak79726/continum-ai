import os
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from typing import Dict, Any, Optional

from app.core.config import settings
from app.core.dependencies import get_current_user, is_demo_account
from app.models.all_models import AuditLog, PlatformSetting, User
from app.core.security import encrypt_secret
from app.services.ai_engine.provider import (
    _redact_api_key,
    get_ai_engine,
    resolve_ai_configuration,
)
from sqlalchemy.orm import Session
from app.database.session import get_db

router = APIRouter(prefix="/settings", tags=["Settings"])

SUPPORTED_AI_PROVIDERS = {"gemini", "demo"}

class SettingsUpdate(BaseModel):
    ai_provider: Optional[str] = None
    ai_api_key: Optional[str] = None
    ai_model: Optional[str] = None

@router.get("/status")
def get_system_settings_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    db_sess = db if hasattr(db, "query") else None
    cfg = resolve_ai_configuration(db_sess)
    has_api_key = bool(cfg["api_key"] and len(cfg["api_key"].strip()) > 5)
    live_llm_ready = cfg["provider"] == "gemini" and has_api_key
    
    is_postgres = settings.DATABASE_URL.startswith("postgresql")
    is_qdrant = settings.VECTOR_STORE_PROVIDER.lower().strip() == "qdrant" and bool(settings.QDRANT_URL.strip())
    db_label = "PostgreSQL (Neon / SQLAlchemy)" if is_postgres else "SQLite (SQLAlchemy with PostgreSQL Parity)"
    vector_label = "Qdrant Cloud Persistent Vector Store" if is_qdrant else "ChromaDB Persistent Store"

    return {
        "user": {
            "id": current_user.id,
            "name": current_user.name,
            "email": current_user.email,
            "role": current_user.role
        },
        "ai_engine": {
            "provider": cfg["provider"],
            "model": cfg["model"],
            "config_source": cfg.get("config_source", "unset"),
            "embedding_model": settings.EMBEDDING_MODEL,
            "low_memory_mode": settings.LOW_MEMORY_MODE,
            "is_api_key_configured": has_api_key,
            "live_llm_ready": live_llm_ready,
            "provider_exclusivity": "google_gemini_only",
            "mode": "Live Google Gemini API" if live_llm_ready else (
                "Extractive RAG Engine (Degraded Mode — No Gemini Key Configured)"
            ),
            "provider_switchable": True
        },
        "storage": {
            "vector_store": vector_label,
            "vector_dir": (settings.QDRANT_URL if is_qdrant else settings.CHROMA_PERSIST_DIRECTORY) if (current_user.role == "ADMIN" and not is_demo_account(current_user)) else "[RESTRICTED]",
            "upload_dir": settings.UPLOAD_DIRECTORY if (current_user.role == "ADMIN" and not is_demo_account(current_user)) else "[RESTRICTED]",
            "database": db_label
        },
        "app_info": {
            "name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "tagline": "Every project should remember what its people know."
        }
    }

@router.put("")
def update_system_settings(
    update_in: SettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    if current_user.role != "ADMIN" or is_demo_account(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only non-demo system administrators can modify platform AI settings."
        )

    def _upsert_setting(key: str, val: Optional[str], is_secret: bool = False) -> None:
        row = db.query(PlatformSetting).filter(PlatformSetting.setting_key == key).first()
        if not row:
            row = PlatformSetting(setting_key=key, setting_value=val, is_secret=is_secret, updated_by=current_user.id)
            db.add(row)
        else:
            row.setting_value = val
            row.is_secret = is_secret
            row.updated_by = current_user.id

    if update_in.ai_provider:
        normalized_provider = update_in.ai_provider.lower().strip()
        if normalized_provider not in SUPPORTED_AI_PROVIDERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Unsupported AI provider '{normalized_provider}'. "
                    f"Continuum AI uses Google Gemini exclusively: choose from {sorted(SUPPORTED_AI_PROVIDERS)}."
                ),
            )
        settings.AI_PROVIDER = normalized_provider
        _upsert_setting("ai_provider", normalized_provider, is_secret=False)
    if update_in.ai_api_key is not None and update_in.ai_api_key.strip():
        clean_key = update_in.ai_api_key.strip()
        settings.AI_API_KEY = clean_key
        _upsert_setting("ai_api_key", encrypt_secret(clean_key), is_secret=True)
    if update_in.ai_model:
        clean_model = update_in.ai_model.strip()
        settings.AI_MODEL = clean_model
        _upsert_setting("ai_model", clean_model, is_secret=False)

    if hasattr(db, "add") and hasattr(db, "commit"):
        db.add(
            AuditLog(
                user_id=current_user.id,
                action="SYSTEM_SETTINGS_UPDATED",
                details=f"Admin '{current_user.email}' updated AI engine settings (provider={settings.AI_PROVIDER}, model={settings.AI_MODEL}).",
            )
        )
        db.commit()

    resolved = resolve_ai_configuration(db if hasattr(db, "query") else None)
    return {
        "status": "success",
        "message": "AI Engine settings updated successfully.",
        "ai_provider": resolved["provider"],
        "ai_model": resolved["model"],
        "config_source": resolved.get("config_source", "unset"),
        "is_api_key_configured": bool(resolved.get("api_key")),
    }


def _run_gemini_connection_probe(db_sess: Optional[Session], verify: bool = True) -> Dict[str, Any]:
    cfg = resolve_ai_configuration(db_sess)
    has_key = bool(cfg["api_key"] and len(cfg["api_key"].strip()) > 5)
    env_flags = {
        "AI_PROVIDER_set": bool(os.environ.get("AI_PROVIDER", "").strip()),
        "AI_API_KEY_set": bool(os.environ.get("AI_API_KEY", "").strip()),
        "GEMINI_API_KEY_set": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
        "AI_MODEL_set": bool(os.environ.get("AI_MODEL", "").strip()),
        "GEMINI_MODEL_set": bool(os.environ.get("GEMINI_MODEL", "").strip()),
    }

    if not has_key:
        return {
            "ok": False,
            "provider": cfg["provider"],
            "model": cfg["model"],
            "api_key_configured": False,
            "config_source": cfg.get("config_source", "unset"),
            "live_llm_ready": False,
            "connection_status": "provider_not_configured",
            "error_code": "provider_not_configured",
            "error_detail": "No Gemini API key configured in AI_API_KEY, GEMINI_API_KEY, or encrypted database settings.",
            "http_status": None,
            "latency_ms": 0.0,
            "env_vars_detected": env_flags,
        }

    if not verify:
        return {
            "ok": True,
            "provider": cfg["provider"],
            "model": cfg["model"],
            "api_key_configured": True,
            "config_source": cfg.get("config_source", "unset"),
            "live_llm_ready": True,
            "connection_status": "configured_untested",
            "error_code": None,
            "error_detail": None,
            "http_status": None,
            "latency_ms": None,
            "env_vars_detected": env_flags,
        }

    engine = get_ai_engine(db_sess)
    if not hasattr(engine, "test_connection"):
        return {
            "ok": False,
            "provider": cfg["provider"],
            "model": cfg["model"],
            "api_key_configured": has_key,
            "config_source": cfg.get("config_source", "unset"),
            "live_llm_ready": False,
            "connection_status": "provider_not_configured",
            "error_code": "provider_not_configured",
            "error_detail": "Active AI engine does not support live Gemini connection checks.",
            "http_status": None,
            "latency_ms": 0.0,
            "env_vars_detected": env_flags,
        }

    probe = engine.test_connection()
    ok = bool(probe.get("connected") or probe.get("ok"))
    err_code = probe.get("error_code")
    raw_err = probe.get("error_detail")
    err_detail = _redact_api_key(str(raw_err), cfg["api_key"]) if raw_err else None
    return {
        "ok": ok,
        "provider": "gemini",
        "model": probe.get("model") or cfg["model"],
        "api_key_configured": True,
        "config_source": cfg.get("config_source", "unset"),
        "live_llm_ready": ok,
        "connection_status": "connected" if ok else (err_code or "failed"),
        "error_code": err_code,
        "error_detail": err_detail,
        "http_status": probe.get("http_status"),
        "latency_ms": probe.get("latency_ms"),
        "available_models": probe.get("available_models"),
        "response_preview": probe.get("response_preview") if ok else None,
        "env_vars_detected": env_flags,
    }


@router.post("/test-gemini")
def test_gemini_connection(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Perform a live Gemini generateContent test call and report granular status."""
    db_sess = db if hasattr(db, "query") else None
    return _run_gemini_connection_probe(db_sess, verify=True)


@router.get("/diagnostics")
def get_ai_provider_diagnostics(
    verify: bool = Query(default=True, description="Run live generateContent connectivity probe when key is present"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Secure provider diagnostics endpoint (never exposes API keys)."""
    db_sess = db if hasattr(db, "query") else None
    return _run_gemini_connection_probe(db_sess, verify=verify)
