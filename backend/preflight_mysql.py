"""Pre-flight & self-healing check for local MySQL before starting FastAPI.

Usage:
    python backend/preflight_mysql.py --print-target   # prints HOST|PORT
    python backend/preflight_mysql.py --check-port     # exit 0 if TCP reachable
    python backend/preflight_mysql.py                  # full login/version/DB check
"""

import contextlib
import io
import socket
import sys
from pathlib import Path

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

if "--print-target" in sys.argv:
    with contextlib.redirect_stdout(io.StringIO()):
        from app.config import DB_CHARSET, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402
else:
    from app.config import DB_CHARSET, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402


def check_port(host: str = DB_HOST, port: int = DB_PORT, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    if "--print-target" in sys.argv:
        print(f"{DB_HOST}|{DB_PORT}")
        return 0

    if "--check-port" in sys.argv:
        return 0 if check_port() else 1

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
            print(f"[WARNING] MySQL access denied for user '{DB_USER}'@{DB_HOST}.")
            print("          Verify DB_USER and DB_PASS in .env.")
            print("          For a fresh local MySQL setup, run as root:")
            print(
                f"            CREATE DATABASE IF NOT EXISTS `{DB_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
            )
            print(
                f"            CREATE USER IF NOT EXISTS '{DB_USER}'@'localhost' "
                "IDENTIFIED BY '<your-password>';"
            )
            print(
                f"            GRANT ALL PRIVILEGES ON `{DB_NAME}`.* "
                f"TO '{DB_USER}'@'localhost'; FLUSH PRIVILEGES;"
            )
        else:
            print(f"[WARNING] MySQL pre-flight check failed: {err}")
        return 0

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
                        f"[WARNING] Database '{safe_db}' missing and could not be auto-created ({err})."
                    )
                    print(
                        f"          Create it manually: CREATE DATABASE `{safe_db}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                    )
                    return 0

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
