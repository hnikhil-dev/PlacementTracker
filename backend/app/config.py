import os
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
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

# Database Configuration
RAW_DB_URL = os.getenv("DATABASE_URL", "").strip().strip('"').strip("'")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "postgres")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASS = os.getenv("DB_PASS", "")
DB_SSLMODE = os.getenv("DB_SSLMODE", "")

if RAW_DB_URL and (RAW_DB_URL.startswith("postgresql://") or RAW_DB_URL.startswith("postgres://")):
    try:
        parsed = urlparse(RAW_DB_URL)
        if parsed.hostname:
            DB_HOST = parsed.hostname
        if parsed.port:
            DB_PORT = str(parsed.port)
        if parsed.path and len(parsed.path) > 1:
            DB_NAME = parsed.path.lstrip("/")
        if parsed.username:
            DB_USER = unquote(parsed.username)
        if parsed.password is not None:
            DB_PASS = unquote(parsed.password)
        qs = parse_qs(parsed.query)
        if "sslmode" in qs and qs["sslmode"]:
            DB_SSLMODE = qs["sslmode"][0]
    except Exception as e:
        print(f"WARNING: Failed to parse DATABASE_URL: {e}")

# Supabase Credentials
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().strip('"').strip("'")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip().strip('"').strip("'")
SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET", "resumes").strip().strip('"').strip("'")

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

# Gemini AI API
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")

# Email Settings
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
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
