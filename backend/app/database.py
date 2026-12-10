import json
import csv
import logging
from contextlib import contextmanager
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from app.config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS, DB_SSLMODE

logger = logging.getLogger("placement-tracker.db")

_connection_pool = None


def init_db_pool():
    global _connection_pool
    if _connection_pool is None:
        try:
            logger.info("Initializing PostgreSQL Connection Pool to %s:%s...", DB_HOST, DB_PORT)
            kwargs = dict(
                minconn=2,
                maxconn=20,
                host=DB_HOST,
                port=DB_PORT,
                dbname=DB_NAME,
                user=DB_USER,
                password=DB_PASS,
                connect_timeout=10,
            )
            if DB_SSLMODE:
                kwargs["sslmode"] = DB_SSLMODE
            _connection_pool = pool.ThreadedConnectionPool(**kwargs)
            logger.info("Database Connection Pool successfully initialized.")
        except Exception as e:
            logger.error("Failed to initialize DB pool: %s", e)
            raise e


def close_db_pool():
    global _connection_pool
    if _connection_pool:
        _connection_pool.closeall()
        _connection_pool = None
        logger.info("Database Connection Pool closed.")


def _borrow_healthy_conn():
    """Borrow a live connection from pool; discard stale PgBouncer/idle connections automatically."""
    for _ in range(2):
        conn = _connection_pool.getconn()
        try:
            if conn.closed:
                _connection_pool.putconn(conn, close=True)
                continue
            with conn.cursor() as ping_cur:
                ping_cur.execute("SELECT 1;")
            conn.rollback()
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
            logger.warning("Discarding stale DB connection from pool: %s", e)
            try:
                _connection_pool.putconn(conn, close=True)
            except Exception:
                pass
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
            detail="Database connection is not configured or unavailable. Please configure your DATABASE_URL in .env and restart."
        )

    conn = _borrow_healthy_conn()
    broken = False
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        conn.commit()
    except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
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
        try:
            _connection_pool.putconn(conn, close=broken or bool(conn.closed))
        except Exception:
            pass


def parse_skills(val) -> list[str]:
    """Normalize any database representation of text arrays/lists into a clean Python list."""
    if not val:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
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
    """Normalize any database representation of INTEGER[] into a clean Python list of ints."""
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
