"""Runtime configuration, read from environment variables (see .env.example)."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    production: bool
    api_keys: tuple[str, ...]
    cors_origins: tuple[str, ...]
    data_dir: Path
    chat_rate_limit: int  # requests per minute per client; 0 disables
    max_upload_bytes: int


def _csv(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(v.strip() for v in (os.getenv(name) or default).split(",") if v.strip())


def load_settings() -> Settings:
    settings = Settings(
        production=(os.getenv("APP_ENV") or "development").lower() == "production",
        api_keys=_csv("APP_API_KEYS"),
        cors_origins=_csv("CORS_ORIGINS", "http://127.0.0.1:5500,http://localhost:5500"),
        data_dir=Path(os.getenv("DATA_DIR") or ROOT / "var"),
        chat_rate_limit=int(os.getenv("CHAT_RATE_LIMIT") or 20),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_MB") or 10) * 1024 * 1024,
    )
    if settings.production:
        if not settings.api_keys:
            raise RuntimeError("APP_ENV=production requires APP_API_KEYS")
        if any(len(key) < 24 for key in settings.api_keys):
            raise RuntimeError("APP_API_KEYS must be at least 24 characters each in production")
        if "*" in settings.cors_origins:
            raise RuntimeError("CORS_ORIGINS can't be * in production")
    return settings
