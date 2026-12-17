
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

class Config:
    # Never fall back to a known secret: if SECRET_KEY is not set in the
    # environment, generate a fresh per-process key (sessions simply
    # reset on restart). Set SECRET_KEY in production for stable sessions.
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_urlsafe(32)

    DATABASE = BASE_DIR / "community_box.db"

    UPLOAD_FOLDER = BASE_DIR / "uploads"

    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB

    ALLOWED_EXTENSIONS = {
        "png",
        "jpg",
        "jpeg",
        "webp"
    }

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    DEBUG = os.environ.get("FLASK_DEBUG", "") in ("1", "true", "True")
    MAIL_SERVER = "smtp.gmail.com"
    MAIL_PORT = 587
    MAIL_USE_TLS = True

    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")

    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_USERNAME")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024