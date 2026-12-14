from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Dict, Any, Optional

from app.core.config import settings
from app.core.dependencies import get_current_user, is_demo_account
from app.models.all_models import AuditLog, PlatformSetting, User
from app.core.security import encrypt_secret
from app.services.ai_engine.provider import resolve_ai_configuration
from sqlalchemy.orm import Session
from app.database.session import get_db

router = APIRouter(prefix="/settings", tags=["Settings"])

SUPPORTED_AI_PROVIDERS = {"demo", "gemini", "openai", "groq", "anthropic", "ollama"}

class SettingsUpdate(BaseModel):
    ai_provider: Optional[str] = None
    ai_api_key: Optional[str] = None
    ai_model: Optional[str] = None

@router.get("/status")
def get_system_settings_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    cfg = resolve_ai_configuration(db)
    has_api_key = bool(cfg["api_key"] and len(cfg["api_key"].strip()) > 5)
    live_llm_ready = cfg["provider"] != "demo" and (has_api_key or cfg["provider"] == "ollama")
    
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
            "embedding_model": settings.EMBEDDING_MODEL,
            "low_memory_mode": settings.LOW_MEMORY_MODE,
            "is_api_key_configured": has_api_key,
            "live_llm_ready": live_llm_ready,
            "mode": "Live AI API" if live_llm_ready else (
                "Extractive RAG Engine (Degraded Mode — No LLM Key Configured)"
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
                detail=f"Unsupported AI provider '{normalized_provider}'. Choose from: {sorted(SUPPORTED_AI_PROVIDERS)}"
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

    return {
        "status": "success",
        "message": "AI Engine settings updated successfully.",
        "ai_provider": settings.AI_PROVIDER,
        "ai_model": settings.AI_MODEL,
        "is_api_key_configured": bool(settings.AI_API_KEY)
    }
