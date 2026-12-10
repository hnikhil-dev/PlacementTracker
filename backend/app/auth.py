import datetime
import logging
import uuid
import bcrypt
from jose import jwt, JWTError
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.config import JWT_SECRET, JWT_ALGORITHM, JWT_EXPIRATION_SECONDS
from app.database import get_db, parse_skills

logger = logging.getLogger("placement-tracker.auth")
security = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=10)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password:
        return False
    if hashed_password.startswith("$2a$") or hashed_password.startswith("$2b$") or hashed_password.startswith("$2y$"):
        try:
            return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
        except Exception:
            return False
    return False


def create_access_token(user_id: uuid.UUID | str, email: str, role: str, token_version: int = 1) -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    expire = now + datetime.timedelta(seconds=JWT_EXPIRATION_SECONDS)
    payload = {
        "sub": str(user_id),
        "id": str(user_id),
        "email": email,
        "role": role,
        "tv": int(token_version or 1),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError:
        return None


def _fetch_user_by_id(user_id: str, expected_tv: int | None = None) -> dict | None:
    with get_db() as cur:
        cur.execute("""
            SELECT id, full_name, email, role, resume_link,
                   skills, verified_skills, batch_year, department, cgpa,
                   college_verified, is_active, token_version, must_change_password, created_at
            FROM public.users
            WHERE id = %s;
        """, (user_id,))
        user = cur.fetchone()
    if not user:
        return None
    if user.get("is_active") is False:
        return None
    if expected_tv is not None and int(user.get("token_version") or 1) != int(expected_tv):
        return None
    user["id"] = str(user["id"])
    user["skills"] = parse_skills(user.get("skills"))
    user["verified_skills"] = parse_skills(user.get("verified_skills"))
    return dict(user)


def get_current_user(auth_header: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    if not auth_header or not auth_header.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(auth_header.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = _fetch_user_by_id(payload["sub"], expected_tv=payload.get("tv", 1))
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session revoked or account disabled. Please login again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_current_user(request: Request) -> dict | None:
    auth = request.headers.get("Authorization")
    if not auth or not auth.startswith("Bearer "):
        return None
    token = auth[len("Bearer "):].strip()
    payload = decode_token(token)
    if not payload or "sub" not in payload:
        return None
    try:
        return _fetch_user_by_id(payload["sub"], expected_tv=payload.get("tv", 1))
    except Exception:
        return None


def require_role(*allowed_roles: str):
    normalized = {r.lower() for r in allowed_roles}

    def _dependency(user: dict = Depends(get_current_user)) -> dict:
        if (user.get("role") or "").lower() not in normalized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {', '.join(sorted(normalized))}",
            )
        return user

    return _dependency


require_admin = require_role("admin")
require_student = require_role("student")
require_exam_section = require_role("exam_section")
require_admin_or_exam = require_role("admin", "exam_section")
