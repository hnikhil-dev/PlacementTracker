import os
from pathlib import Path
from urllib.parse import urlparse, unquote
from dotenv import load_dotenv

# Search for .env in current, root, and parent directories
base_dir = Path(__file__).resolve().parent.parent.parent
env_candidates = [
    base_dir / ".env",
    Path.cwd() / ".env",
    Path.cwd().parent / ".env",
]

env_loaded = False
for env_path in env_candidates:
    if env_path.exists():
        load_dotenv(dotenv_path=env_path)
        print(f"INFO: Loaded environment variables from {env_path}")
        env_loaded = True
        break

if not env_loaded:
    print("INFO: No .env file found, using system environment variables.")

# Local MySQL Database Configuration
RAW_DB_URL = os.getenv("DATABASE_URL", "").strip().strip('"').strip("'")
DB_HOST = os.getenv("DB_HOST", "localhost").strip()
DB_PORT = int(os.getenv("DB_PORT", "3306").strip() or "3306")
DB_NAME = os.getenv("DB_NAME", "placement_tracker").strip()
DB_USER = os.getenv("DB_USER", "placement_user").strip()
DB_PASS = os.getenv("DB_PASS", "").strip()
DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4").strip()

if RAW_DB_URL and (RAW_DB_URL.startswith("mysql://") or RAW_DB_URL.startswith("mysql+pymysql://")):
    try:
        parsed = urlparse(RAW_DB_URL)
        if parsed.hostname:
            DB_HOST = parsed.hostname
        if parsed.port:
            DB_PORT = int(parsed.port)
        if parsed.path and len(parsed.path) > 1:
            DB_NAME = parsed.path.lstrip("/")
        if parsed.username:
            DB_USER = unquote(parsed.username)
        if parsed.password is not None:
            DB_PASS = unquote(parsed.password)
    except Exception as e:
        print(f"WARNING: Failed to parse MySQL DATABASE_URL: {e}")

# Local Disk Storage for Uploaded PDFs (zero cloud dependency)
_raw_storage = os.getenv("LOCAL_STORAGE_DIR", "").strip().strip('"').strip("'")
LOCAL_STORAGE_DIR = Path(_raw_storage) if _raw_storage else (base_dir / "uploads" / "resumes")
if not LOCAL_STORAGE_DIR.is_absolute():
    LOCAL_STORAGE_DIR = (base_dir / LOCAL_STORAGE_DIR).resolve()

# Security / JWT
DEFAULT_JWT_FALLBACK = "super_secret_random_string_min_32_characters_long_for_security"
JWT_SECRET = os.getenv("JWT_SECRET", DEFAULT_JWT_FALLBACK).strip().strip('"').strip("'")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_SECONDS = 7 * 24 * 60 * 60  # 7 days

# Domain allowlist for self-registration (comma-separated, e.g. "college.edu,ac.in"; empty = allow any)
ALLOWED_EMAIL_DOMAINS = [
    d.strip().lower().lstrip("@")
    for d in os.getenv("ALLOWED_EMAIL_DOMAINS", "").split(",")
    if d.strip()
]
DISABLE_DEFAULT_USER_SEED = os.getenv("DISABLE_DEFAULT_USER_SEED", "false").strip().lower() in ("1", "true", "yes")
STRICT_SECURITY = os.getenv("STRICT_SECURITY", "false").strip().lower() in ("1", "true", "yes")

# Gemini AI API (Optional — 17-subject offline question bank works with zero cloud API keys)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")

# Email Settings (Optional local/institutional SMTP)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USER = os.getenv("EMAIL_USER", "").strip()
EMAIL_PASS = os.getenv("EMAIL_PASS", "").strip()

# Server & CORS
PORT = int(os.getenv("PORT", "8080"))
APP_URL = os.getenv("APP_URL", f"http://localhost:{PORT}").strip().rstrip("/")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()

if ENVIRONMENT == "production" and (JWT_SECRET == DEFAULT_JWT_FALLBACK or len(JWT_SECRET) < 32):
    msg = "SECURITY WARNING: Production environment is using default or weak JWT_SECRET! Set a strong >=32-char JWT_SECRET in .env."
    print(msg)
    if STRICT_SECURITY:
        raise RuntimeError(msg)

_raw_origins = os.getenv("ALLOWED_ORIGINS", "").strip()
if _raw_origins:
    ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()]
else:
    ALLOWED_ORIGINS = [
        f"http://localhost:{PORT}",
        f"http://127.0.0.1:{PORT}",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
        APP_URL,
    ]
