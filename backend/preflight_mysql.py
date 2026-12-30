"""Pre-flight & self-healing helper for local MySQL and .env before starting FastAPI.

Usage:
    python backend/preflight_mysql.py --init-env       # migrate/create .env & generate strong JWT_SECRET
    python backend/preflight_mysql.py --print-target   # prints HOST|PORT (no extra stdout)
    python backend/preflight_mysql.py --check-port     # exit 0 if TCP reachable
    python backend/preflight_mysql.py                  # full login/version/DB check (exit 1 on fatal error)
"""

import contextlib
import datetime
import io
import re
import secrets
import shutil
import socket
import sys
from pathlib import Path

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

KNOWN_LEGACY_ENV_MARKERS = (
    "SUPABASE_URL",
    "SUPABASE_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_ANON_KEY",
    "POSTGRES://",
    "POSTGRESQL://",
)

KNOWN_WEAK_JWT_SECRETS = (
    "<generate-strong-jwt-secret>",
    "placement_tracker_jwt_super_secure_random_production_key_2026_xyz987",
    "super_secret_random_string_min_32_characters_long_for_security",
)


def init_or_heal_env() -> int:
    """Create .env from .env.example, migrate legacy Supabase .env, and ensure strong JWT_SECRET."""
    env_path = ROOT_DIR / ".env"
    example_path = ROOT_DIR / ".env.example"

    if not env_path.exists():
        if example_path.exists():
            shutil.copyfile(example_path, env_path)
            print("[INFO] Created .env from .env.example (Local MySQL template).")
        else:
            print("[WARNING] Neither .env nor .env.example was found.")
            return 1
    else:
        raw = env_path.read_text(encoding="utf-8", errors="ignore")
        upper = raw.upper()
        is_legacy = any(marker in upper for marker in KNOWN_LEGACY_ENV_MARKERS)
        if is_legacy and example_path.exists():
            backup_path = ROOT_DIR / ".env.supabase.bak"
            if backup_path.exists():
                stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_path = ROOT_DIR / f".env.supabase.{stamp}.bak"
            shutil.copyfile(env_path, backup_path)
            shutil.copyfile(example_path, env_path)
            print(
                f"[WARNING] Detected outdated Supabase/PostgreSQL .env! "
                f"Backed up to {backup_path.name} and replaced with fresh Local MySQL .env."
            )

    content = env_path.read_text(encoding="utf-8", errors="ignore")
    updated = False

    match = re.search(r"(?m)^JWT_SECRET=(.*)$", content)
    current_jwt = match.group(1).strip().strip('"').strip("'") if match else ""
    if not current_jwt or current_jwt in KNOWN_WEAK_JWT_SECRETS or len(current_jwt) < 32:
        new_secret = secrets.token_urlsafe(48)
        if match:
            content = re.sub(
                r"(?m)^JWT_SECRET=.*$",
                f"JWT_SECRET={new_secret}",
                content,
                count=1,
            )
        else:
            content = content.rstrip() + f"\nJWT_SECRET={new_secret}\n"
        updated = True
        print("[INFO] Generated a unique strong JWT_SECRET in .env.")

    if updated:
        env_path.write_text(content, encoding="utf-8")

    # Exit code 2 signals callers that DB_PASS placeholder still needs user input
    if "<your-mysql-password>" in content.lower():
        return 2
    return 0


def check_port(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    if "--init-env" in sys.argv:
        return init_or_heal_env()

    if "--print-target" in sys.argv:
        with contextlib.redirect_stdout(io.StringIO()):
            from app.config import DB_HOST, DB_PORT
        print(f"{DB_HOST}|{DB_PORT}")
        return 0

    from app.config import DB_CHARSET, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER

    if "--check-port" in sys.argv:
        return 0 if check_port(DB_HOST, DB_PORT) else 1

    import pymysql

    try:
        conn = pymysql.connect(
            host=DB_HOST,
            port=int(DB_PORT),
            user=DB_USER,
            password=DB_PASS,
            charset=DB_CHARSET,
            connect_timeout=5,
            autocommit=True,
        )
    except pymysql.err.OperationalError as err:
        code = err.args[0] if err.args else None
        if code == 1045:
            print(f"[ERROR] MySQL access denied for user '{DB_USER}'@{DB_HOST}.")
            print("        Verify DB_USER and DB_PASS in .env.")
            print("        To create the local database & app user, run as MySQL root:")
            print(
                f"          CREATE DATABASE IF NOT EXISTS `{DB_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
            )
            print(
                f"          CREATE USER IF NOT EXISTS '{DB_USER}'@'localhost' "
                "IDENTIFIED BY '<your-password>';"
            )
            print(
                f"          GRANT ALL PRIVILEGES ON `{DB_NAME}`.* "
                f"TO '{DB_USER}'@'localhost'; FLUSH PRIVILEGES;"
            )
        else:
            print(f"[ERROR] MySQL pre-flight check failed: {err}")
        return 1

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT VERSION();")
            ver = str(cur.fetchone()[0])
            parts = ver.split("-")[0].split(".")
            try:
                ver_tuple = tuple(int(x) for x in parts[:3])
            except ValueError:
                ver_tuple = (0, 0, 0)

            if ver_tuple < (8, 0, 13):
                print(
                    f"[WARNING] Detected MySQL {ver}. MySQL 8.0.13+ "
                    "(8.4 LTS recommended) is required by mysql_setup.sql."
                )

            safe_db = DB_NAME.replace("`", "")
            cur.execute("SHOW DATABASES LIKE %s;", (DB_NAME,))
            if not cur.fetchone():
                try:
                    cur.execute(
                        f"CREATE DATABASE IF NOT EXISTS `{safe_db}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                    )
                    print(f"[INFO] Self-healed: created missing MySQL database '{safe_db}'.")
                except pymysql.MySQLError as err:
                    print(
                        f"[ERROR] Database '{safe_db}' missing and could not be auto-created ({err})."
                    )
                    print(
                        f"        Create it manually as root: CREATE DATABASE `{safe_db}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                    )
                    return 1

            cur.execute(f"USE `{safe_db}`;")
            cur.execute("SHOW TABLES;")
            tables = cur.fetchall()
            if not tables:
                print(
                    f"[INFO] Connected to MySQL {ver} "
                    f"(database '{safe_db}' is empty — schema will auto-initialize on startup)."
                )
            else:
                print(
                    f"[OK] MySQL {ver} connected "
                    f"(database: '{safe_db}', tables: {len(tables)})."
                )
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
