import json
import os
import secrets
from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent

UPLOAD_DIR = BASE_DIR / "uploads"
REPORTS_DIR = BASE_DIR / "reports"
HEATMAPS_DIR = UPLOAD_DIR / "heatmaps"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=".env",
        extra="ignore",
    )

    PROJECT_NAME: str = "DeepGuard"
    APP_TITLE: str = "DeepGuard AI — Deepfake Detection System"

    # All API routes are registered under /api.
    API_V1_STR: str = "/api"

    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7

    # Database
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'deepguard.db'}"

    # Supabase
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    ALLOW_SUPABASE_EMAIL_LINKING: bool = False

    # Reverse proxy handling (enable only when deployed behind a trusted proxy like Render/Nginx)
    TRUST_PROXY_HEADERS: bool = False

    # Storage
    UPLOAD_DIR: Path = UPLOAD_DIR
    REPORTS_DIR: Path = REPORTS_DIR
    HEATMAPS_DIR: Path = HEATMAPS_DIR

    # File limits
    MAX_FILE_SIZE_MB: int = 100

    ALLOWED_IMAGE_EXTENSIONS: List[str] = [
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
    ]

    ALLOWED_VIDEO_EXTENSIONS: List[str] = [
        ".mp4",
        ".mov",
        ".avi",
        ".webm",
    ]

    ALLOWED_AUDIO_EXTENSIONS: List[str] = [
        ".mp3",
        ".wav",
        ".m4a",
        ".flac",
    ]

    # AI Engine
    MODEL_PATH: str = str(BASE_DIR / "models")
    DEMO_MODE: bool = True

    DEFAULT_MODEL_NAME: str = (
        "DeepGuard Multi-Modal Forensic Engine"
    )

    DEFAULT_MODEL_VERSION: str = "v1.2.0-forensic"

    # CORS
    BACKEND_CORS_ORIGINS: List[str] = [
        "https://deepguard-ai-isaac.onrender.com",
        "https://deepguard-frontend-slrj.onrender.com",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    CORS_ORIGINS: Optional[str] = None

    @property
    def effective_cors_origins(self) -> List[str]:
        if not self.CORS_ORIGINS:
            return [o for o in self.BACKEND_CORS_ORIGINS if o != "*"]
        raw = self.CORS_ORIGINS.strip()
        if not raw:
            return [o for o in self.BACKEND_CORS_ORIGINS if o != "*"]
        parsed: List[str] = []
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                parsed = [str(item).strip() for item in data if str(item).strip() and str(item).strip() != "*"]
            elif isinstance(data, str) and data.strip() and data.strip() != "*":
                parsed = [data.strip()]
        except Exception:
            parsed = [part.strip() for part in raw.split(",") if part.strip() and part.strip() != "*"]
        return parsed if parsed else [o for o in self.BACKEND_CORS_ORIGINS if o != "*"]


settings = Settings()

if not settings.SECRET_KEY or settings.SECRET_KEY == "change-this-secret-key-in-production":
    print("WARNING: SECRET_KEY is not set; generating an ephemeral secret key for this process.")
    settings.SECRET_KEY = secrets.token_urlsafe(32)

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
os.makedirs(settings.REPORTS_DIR, exist_ok=True)
os.makedirs(settings.HEATMAPS_DIR, exist_ok=True)
