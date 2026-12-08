from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from typing import Dict, Any, Optional

from app.core.config import settings
from app.core.dependencies import get_current_user, is_demo_account
from app.models.all_models import AuditLog, User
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
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    has_api_key = bool(settings.AI_API_KEY and len(settings.AI_API_KEY.strip()) > 5)
    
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
            "provider": settings.AI_PROVIDER,
            "model": settings.AI_MODEL,
            "embedding_model": settings.EMBEDDING_MODEL,
            "low_memory_mode": settings.LOW_MEMORY_MODE,
            "is_api_key_configured": has_api_key,
            "mode": "Live AI API" if has_api_key else (
                "Lightweight Vector Engine (Low-Memory Mode)" if settings.LOW_MEMORY_MODE else "SentenceTransformers / Local Engine"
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

    if update_in.ai_provider:
        normalized_provider = update_in.ai_provider.lower().strip()
        if normalized_provider not in SUPPORTED_AI_PROVIDERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported AI provider '{normalized_provider}'. Choose from: {sorted(SUPPORTED_AI_PROVIDERS)}"
            )
        settings.AI_PROVIDER = normalized_provider
    if update_in.ai_api_key is not None:
        settings.AI_API_KEY = update_in.ai_api_key.strip()
    if update_in.ai_model:
        settings.AI_MODEL = update_in.ai_model.strip()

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
