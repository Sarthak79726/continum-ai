import os
import json
from typing import List, Union
from pydantic_settings import BaseSettings
from pydantic import Field, field_validator

class Settings(BaseSettings):
    PROJECT_NAME: str = "Continuum AI"
    VERSION: str = "2.0.0"
    API_V1_STR: str = "/api"
    ENVIRONMENT: str = "development"  # development, staging, production

    DATABASE_URL: str = "sqlite:///./continuum_ai.db"

    JWT_SECRET_KEY: str = "continuum-ai-super-secret-key-change-in-production-2025"
    ENCRYPTION_KEY: str = ""  # Optional dedicated secret for encrypting persisted GitHub tokens across JWT rotations
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # 30 minutes short-lived access token
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7      # 7 days rotating refresh session
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 15
    MAX_LOGIN_ATTEMPTS: int = 5
    LOCKOUT_MINUTES: int = 15

    # AI & Embedding Configuration (Google Gemini exclusive live LLM)
    AI_PROVIDER: str = "gemini"  # gemini | demo (extractive fallback only when unconfigured)
    AI_API_KEY: str = ""
    AI_MODEL: str = "gemini-2.5-flash"
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    LOW_MEMORY_MODE: bool = False  # Set true on <=512MB RAM plans to avoid PyTorch OOM
    AUTO_SEED_DEMO: bool = False   # Disabled by default; never auto-seed synthetic demo data on live deployments

    # Vector Store Configuration (chroma | qdrant)
    VECTOR_STORE_PROVIDER: str = "chroma"
    CHROMA_PERSIST_DIRECTORY: str = "./chroma_data"
    CHROMA_HOST: str = ""
    CHROMA_PORT: int = 8000
    CHROMA_SSL: bool = False
    QDRANT_URL: str = ""
    QDRANT_API_KEY: str = ""

    UPLOAD_DIRECTORY: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 20 * 1024 * 1024  # 20 MB

    # GitHub App Integration (production repository onboarding & webhooks)
    GITHUB_APP_ID: str = ""
    GITHUB_APP_SLUG: str = ""
    GITHUB_APP_PRIVATE_KEY: str = ""
    GITHUB_WEBHOOK_SECRET: str = ""
    GITHUB_APP_CLIENT_ID: str = ""
    GITHUB_APP_CLIENT_SECRET: str = ""
    GITHUB_APP_CALLBACK_URL: str = ""

    FRONTEND_URL: str = ""
    CORS_ORIGIN_REGEX: str = ""
    CORS_ORIGINS: Union[List[str], str] = [
        "https://continum-ai-phi.vercel.app",
        "https://continuum-ai.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000"
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v):
        """Allows CORS_ORIGINS to be configured as a JSON array string, comma-separated string, or Python list."""
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return []
            if v.startswith("[") and v.endswith("]"):
                try:
                    parsed = json.loads(v)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if str(item).strip()]
                except Exception:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        elif isinstance(v, (list, tuple, set)):
            return [str(item).strip() for item in v if str(item).strip()]
        return v

    model_config = {
        "env_file": ".env",
        "case_sensitive": False,
        "extra": "ignore"
    }

    def model_post_init(self, __context):
        def _clean_env_str(val: str) -> str:
            cleaned = (val or "").strip()
            if len(cleaned) >= 2 and (
                (cleaned.startswith('"') and cleaned.endswith('"'))
                or (cleaned.startswith("'") and cleaned.endswith("'"))
            ):
                cleaned = cleaned[1:-1].strip()
            return cleaned

        self.DATABASE_URL = _clean_env_str(self.DATABASE_URL)
        self.QDRANT_URL = _clean_env_str(self.QDRANT_URL).rstrip("/")
        for suffix in ("/collections", "/dashboard"):
            if self.QDRANT_URL.lower().endswith(suffix):
                self.QDRANT_URL = self.QDRANT_URL[: -len(suffix)].rstrip("/")
        if self.QDRANT_URL and not self.QDRANT_URL.startswith(("http://", "https://")):
            self.QDRANT_URL = f"https://{self.QDRANT_URL}"

        self.QDRANT_API_KEY = _clean_env_str(self.QDRANT_API_KEY)
        if self.QDRANT_API_KEY.lower().startswith("bearer "):
            self.QDRANT_API_KEY = self.QDRANT_API_KEY[7:].strip()

        self.FRONTEND_URL = _clean_env_str(self.FRONTEND_URL)
        self.ENCRYPTION_KEY = _clean_env_str(self.ENCRYPTION_KEY)
        self.AI_API_KEY = _clean_env_str(self.AI_API_KEY)
        self.CORS_ORIGIN_REGEX = _clean_env_str(self.CORS_ORIGIN_REGEX)
        self.GITHUB_APP_ID = _clean_env_str(self.GITHUB_APP_ID)
        self.GITHUB_APP_SLUG = _clean_env_str(self.GITHUB_APP_SLUG)
        self.GITHUB_APP_PRIVATE_KEY = (
            _clean_env_str(self.GITHUB_APP_PRIVATE_KEY)
            .replace("\\\\r\\\\n", "\n")
            .replace("\\\\n", "\n")
            .replace("\\r\\n", "\n")
            .replace("\\n", "\n")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )
        self.GITHUB_WEBHOOK_SECRET = _clean_env_str(self.GITHUB_WEBHOOK_SECRET)
        self.GITHUB_APP_CLIENT_ID = _clean_env_str(self.GITHUB_APP_CLIENT_ID)
        self.GITHUB_APP_CLIENT_SECRET = _clean_env_str(self.GITHUB_APP_CLIENT_SECRET)
        self.GITHUB_APP_CALLBACK_URL = _clean_env_str(self.GITHUB_APP_CALLBACK_URL)

        # 1. Normalize PostgreSQL URLs for SQLAlchemy 2.0 + psycopg2 (Neon / Render)
        if self.DATABASE_URL.startswith("postgres://"):
            self.DATABASE_URL = "postgresql+psycopg2://" + self.DATABASE_URL[len("postgres://"):]
        elif self.DATABASE_URL.startswith("postgresql://"):
            self.DATABASE_URL = "postgresql+psycopg2://" + self.DATABASE_URL[len("postgresql://"):]

        # 2. Persistent storage volume auto-configuration (Render Disk / Railway Volume)
        persistent_dir = os.environ.get("PERSISTENT_STORAGE_PATH") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
        if persistent_dir:
            try:
                os.makedirs(persistent_dir, exist_ok=True)
            except Exception:
                pass
            if self.DATABASE_URL == "sqlite:///./continuum_ai.db":
                self.DATABASE_URL = f"sqlite:///{os.path.join(persistent_dir, 'continuum_ai.db').replace(os.sep, '/')}"
            if self.CHROMA_PERSIST_DIRECTORY == "./chroma_data":
                self.CHROMA_PERSIST_DIRECTORY = os.path.join(persistent_dir, "chroma_data").replace(os.sep, '/')
            if self.UPLOAD_DIRECTORY == "./uploads":
                self.UPLOAD_DIRECTORY = os.path.join(persistent_dir, "uploads").replace(os.sep, '/')

        # 3. Auto-select Qdrant Cloud if QDRANT_URL is provided and provider wasn't forced to chroma
        if self.QDRANT_URL and self.QDRANT_URL.strip() and self.VECTOR_STORE_PROVIDER.lower() != "qdrant":
            if "VECTOR_STORE_PROVIDER" not in os.environ:
                self.VECTOR_STORE_PROVIDER = "qdrant"

        # 4. Protect Render Free Tier (512 MB RAM) from PyTorch OOM unless explicitly overridden
        if os.environ.get("RENDER", "").lower() == "true" and "LOW_MEMORY_MODE" not in os.environ:
            self.LOW_MEMORY_MODE = True

        # 5. Populate trusted cloud deployment origins BEFORE CORSMiddleware binds
        if isinstance(self.CORS_ORIGINS, str):
            self.CORS_ORIGINS = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

        def _append_origin(origin_value: str):
            if not origin_value:
                return
            normalized = origin_value.strip().rstrip("/")
            if not normalized.startswith("http"):
                normalized = f"https://{normalized}"
            if normalized not in self.CORS_ORIGINS and normalized != "*":
                self.CORS_ORIGINS.append(normalized)

        if self.FRONTEND_URL:
            for item in self.FRONTEND_URL.split(","):
                if item.strip():
                    _append_origin(item.strip())

        render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
        if render_host:
            _append_origin(render_host)

        railway_domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN") or os.environ.get("RAILWAY_STATIC_URL")
        if railway_domain:
            _append_origin(railway_domain)

    def validate_production_security(self):
        """Enforces security standards in staging and production environments."""
        if self.ENVIRONMENT.lower() in ["production", "staging"]:
            insecure_defaults = [
                "continuum-ai-super-secret-key-change-in-production-2025",
                "secret", "changeme", "password"
            ]
            if (
                self.JWT_SECRET_KEY in insecure_defaults
                or "change-in-production" in self.JWT_SECRET_KEY.lower()
                or "change-me" in self.JWT_SECRET_KEY.lower()
                or len(self.JWT_SECRET_KEY) < 32
            ):
                raise RuntimeError(
                    "CRITICAL SECURITY FAILURE: Insecure or default JWT_SECRET_KEY detected in production. "
                    "You must provide a high-entropy secret key of at least 32 characters via environment variable."
                )

            if isinstance(self.CORS_ORIGINS, str):
                self.CORS_ORIGINS = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

            if "*" in self.CORS_ORIGINS:
                raise RuntimeError(
                    "CRITICAL SECURITY FAILURE: Wildcard '*' CORS origin is forbidden in production mode with credentials enabled. "
                    "Specify exact allowed origins via CORS_ORIGINS environment variable."
                )

            if self.CORS_ORIGIN_REGEX.strip() in (".*", "^.*$", "*"):
                raise RuntimeError(
                    "CRITICAL SECURITY FAILURE: Wildcard CORS_ORIGIN_REGEX is forbidden in production."
                )

settings = Settings()

# Ensure required directories exist
os.makedirs(settings.UPLOAD_DIRECTORY, exist_ok=True)
os.makedirs(settings.CHROMA_PERSIST_DIRECTORY, exist_ok=True)
os.makedirs("./data/sample_documents", exist_ok=True)

