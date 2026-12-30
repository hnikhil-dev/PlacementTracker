import csv
import datetime
import json
import logging
import queue
import threading
from contextlib import contextmanager
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from app.config import DB_CHARSET, DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER

logger = logging.getLogger("placement-tracker.db")


class MySQLConnectionPool:
    """Thread-safe connection pool backed by PyMySQL DictCursor connections."""

    def __init__(self, minconn: int = 2, maxconn: int = 20):
        self.minconn = minconn
        self.maxconn = maxconn
        self._pool: queue.LifoQueue[pymysql.connections.Connection] = queue.LifoQueue(maxsize=maxconn)
        self._lock = threading.Lock()
        self._created = 0

        self._ensure_database_exists()
        for _ in range(minconn):
            conn = self._create_connection()
            self._pool.put(conn)

    def _base_connect_kwargs(self, include_db: bool = True) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "host": DB_HOST,
            "port": int(DB_PORT),
            "user": DB_USER,
            "password": DB_PASS,
            "charset": DB_CHARSET,
            "cursorclass": DictCursor,
            "autocommit": False,
            "connect_timeout": 10,
            "init_command": "SET time_zone = '+00:00'",
        }
        if include_db:
            kwargs["database"] = DB_NAME
        return kwargs

    def _ensure_database_exists(self):
        try:
            conn = pymysql.connect(**self._base_connect_kwargs(include_db=True))
            conn.close()
        except pymysql.err.OperationalError as err:
            # 1049 = Unknown database
            if err.args and err.args[0] == 1049:
                logger.info("Database '%s' does not exist yet. Attempting creation...", DB_NAME)
                safe_db = DB_NAME.replace("`", "")
                conn = pymysql.connect(**self._base_connect_kwargs(include_db=False))
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            f"CREATE DATABASE IF NOT EXISTS `{safe_db}` "
                            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                        )
                    conn.commit()
                    logger.info("Created MySQL database '%s'.", safe_db)
                finally:
                    conn.close()
            else:
                raise

    def _create_connection(self) -> pymysql.connections.Connection:
        with self._lock:
            if self._created >= self.maxconn:
                raise RuntimeError("MySQL connection pool capacity reached.")
            conn = pymysql.connect(**self._base_connect_kwargs(include_db=True))
            self._created += 1
            return conn

    def getconn(self) -> pymysql.connections.Connection:
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            with self._lock:
                if self._created < self.maxconn:
                    conn = pymysql.connect(**self._base_connect_kwargs(include_db=True))
                    self._created += 1
                    return conn
            return self._pool.get(timeout=10)

    def putconn(self, conn: pymysql.connections.Connection | None, close: bool = False):
        if conn is None:
            return
        if close or not getattr(conn, "open", False):
            try:
                if getattr(conn, "open", False):
                    conn.close()
            except Exception:
                pass
            with self._lock:
                self._created = max(0, self._created - 1)
            return

        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                self._created = max(0, self._created - 1)

    def closeall(self):
        while True:
            try:
                conn = self._pool.get_nowait()
            except queue.Empty:
                break
            try:
                if getattr(conn, "open", False):
                    conn.close()
            except Exception:
                pass
        with self._lock:
            self._created = 0


_connection_pool: MySQLConnectionPool | None = None


def init_db_pool():
    global _connection_pool
    if _connection_pool is None:
        try:
            logger.info("Initializing MySQL Connection Pool to %s:%s/%s...", DB_HOST, DB_PORT, DB_NAME)
            _connection_pool = MySQLConnectionPool(minconn=2, maxconn=20)
            logger.info("MySQL Connection Pool successfully initialized.")
        except Exception as e:
            logger.error("Failed to initialize MySQL DB pool: %s", e)
            raise e


def close_db_pool():
    global _connection_pool
    if _connection_pool:
        _connection_pool.closeall()
        _connection_pool = None
        logger.info("MySQL Connection Pool closed.")


def _borrow_healthy_conn() -> pymysql.connections.Connection:
    for _ in range(2):
        conn = _connection_pool.getconn()
        try:
            if not getattr(conn, "open", False):
                _connection_pool.putconn(conn, close=True)
                continue
            conn.ping(reconnect=False)
            conn.rollback()
            return conn
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as e:
            logger.warning("Discarding stale MySQL connection from pool: %s", e)
            _connection_pool.putconn(conn, close=True)
    return _connection_pool.getconn()


@contextmanager
def get_db():
    global _connection_pool
    if _connection_pool is None:
        try:
            init_db_pool()
        except Exception:
            pass

    if _connection_pool is None:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=503,
            detail="MySQL connection is not configured or unavailable. Check local MySQL service and .env credentials.",
        )

    conn = _borrow_healthy_conn()
    broken = False
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as e:
        broken = True
        try:
            conn.rollback()
        except Exception:
            pass
        raise e
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            broken = True
        raise e
    finally:
        _connection_pool.putconn(conn, close=broken or not getattr(conn, "open", False))


def to_json(val: Any) -> str:
    """Serialize Python list/dict for MySQL JSON columns."""
    return json.dumps(val, default=str)


def parse_json_col(val: Any, default: Any = None) -> Any:
    """Safely parse a MySQL JSON column value (which PyMySQL returns as str/bytes)."""
    if val is None:
        return default
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, (bytes, bytearray)):
        val = val.decode("utf-8", errors="replace")
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return default
        try:
            return json.loads(s)
        except Exception:
            return default
    return default


def to_utc_naive(dt: datetime.datetime | None) -> datetime.datetime | None:
    """Normalize an aware or naive datetime to UTC naive datetime for MySQL DATETIME(6)."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


def parse_iso_dt_utc_naive(val: str | None) -> datetime.datetime | None:
    """Parse an ISO-8601 datetime string (e.g. '2026-12-16T10:30:00Z') to UTC naive datetime."""
    if not val or not str(val).strip():
        return None
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        return to_utc_naive(dt)
    except ValueError:
        return val  # Let MySQL validate fallback date/datetime string


def in_placeholders(items: list | tuple) -> str:
    """Return '%s, %s, ...' placeholder string for MySQL IN (...) clauses."""
    return ", ".join(["%s"] * len(items))


def parse_skills(val) -> list[str]:
    """Normalize any database representation of text arrays/JSON lists into a clean Python list."""
    if not val:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, (bytes, bytearray)):
        val = val.decode("utf-8", errors="replace")
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return []
        if val.startswith("[") and val.endswith("]"):
            try:
                res = json.loads(val)
                if isinstance(res, list):
                    return [str(x).strip() for x in res if str(x).strip()]
            except Exception:
                pass
        if val.startswith("{") and val.endswith("}"):
            inner = val[1:-1]
            if not inner:
                return []
            try:
                reader = csv.reader([inner])
                for row in reader:
                    return [x.strip('"').strip() for x in row if x.strip()]
            except Exception:
                return [s.strip().strip('"') for s in inner.split(",") if s.strip()]
        return [s.strip() for s in val.split(",") if s.strip()]
    return []


def parse_int_list(val) -> list[int]:
    """Normalize any database representation of integer lists/JSON arrays into a clean Python list of ints."""
    if not val:
        return []
    items = val if isinstance(val, list) else parse_skills(val)
    result = []
    for item in items:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return result
