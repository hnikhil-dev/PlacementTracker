import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.config import APP_URL, ALLOWED_EMAIL_DOMAINS, EMAIL_USER, EMAIL_PASS
from app.database import get_db, to_json, to_utc_naive
from app.auth import (
    hash_password, verify_password, create_access_token,
    get_current_user
)
from app.services.email_service import send_reset_email
from app.services.eligibility_service import get_active_academic_year, get_student_academic_record
from app.services.rate_limit import rate_limit_login, rate_limit_register, rate_limit_forgot_pw

logger = logging.getLogger("placement-tracker.routers.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    full_name: str
    email: str
    password: str
    branch_id: str | None = None
    study_year: int = 4
    is_dse: bool = False
    batch_year: int | None = None
    roll_number: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


class UpdatePasswordRequest(BaseModel):
    currentPassword: str
    newPassword: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    newPassword: str


@router.post("/register", dependencies=[Depends(rate_limit_register)])
def register(req: RegisterRequest):
    email_clean = req.email.strip().lower()
    if not req.full_name or not req.full_name.strip():
        raise HTTPException(status_code=400, detail="Full name is required.")
    if not email_clean or "@" not in email_clean:
        raise HTTPException(status_code=400, detail="A valid email address is required.")
    if ALLOWED_EMAIL_DOMAINS:
        domain = email_clean.rsplit("@", 1)[-1]
        if not any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS):
            raise HTTPException(
                status_code=403,
                detail=f"Registration is restricted to institutional email domain(s): {', '.join(ALLOWED_EMAIL_DOMAINS)}"
            )
    if not req.password or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    if req.study_year not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="study_year must be 1, 2, 3, or 4.")

    with get_db() as cur:
        cur.execute("SELECT id FROM users WHERE LOWER(email) = %s;", (email_clean,))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="User already exists")

        branch_id = None
        branch_code = None
        if req.branch_id:
            try:
                b_uuid = str(uuid.UUID(req.branch_id))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid branch_id format.")
            cur.execute("SELECT id, code FROM branches WHERE id = %s AND is_active = TRUE;", (b_uuid,))
            b_row = cur.fetchone()
            if not b_row:
                raise HTTPException(status_code=400, detail="Selected branch does not exist or is inactive.")
            branch_id = str(b_row["id"])
            branch_code = b_row["code"]
        else:
            cur.execute("SELECT id, code FROM branches WHERE is_active = TRUE ORDER BY code ASC LIMIT 1;")
            b_row = cur.fetchone()
            if b_row:
                branch_id = str(b_row["id"])
                branch_code = b_row["code"]

        active_year = get_active_academic_year(cur)

        hashed = hash_password(req.password)
        new_id = str(uuid.uuid4())
        now = to_utc_naive(datetime.datetime.now(datetime.timezone.utc))

        cur.execute("""
            INSERT INTO users (
                id, full_name, email, password_hash, role,
                batch_year, department, created_at, skills, verified_skills,
                is_active, token_version, must_change_password
            )
            VALUES (%s, %s, %s, %s, 'student', %s, %s, %s, %s, %s, TRUE, 1, FALSE);
        """, (
            new_id, req.full_name.strip(), email_clean, hashed,
            req.batch_year or 0, branch_code, now, to_json([]), to_json([])
        ))
        new_user = {
            "id": new_id,
            "full_name": req.full_name.strip(),
            "email": email_clean,
            "role": "student",
            "token_version": 1,
        }

        cur.execute("""
            INSERT INTO student_academic_records (
                id, user_id, academic_year_id, branch_id, study_year, is_dse,
                batch_year, roll_number, verification_status, marks_locked
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Pending', FALSE);
        """, (
            str(uuid.uuid4()), new_id, active_year["id"], branch_id, req.study_year, bool(req.is_dse),
            req.batch_year, (req.roll_number or "").strip() or None
        ))

    token = create_access_token(new_user["id"], new_user["email"], new_user["role"], new_user.get("token_version", 1))
    return {
        "token": token,
        "user": {
            "id": str(new_user["id"]),
            "full_name": new_user["full_name"],
            "email": new_user["email"],
            "role": new_user["role"],
            "must_change_password": False,
            "active_academic_year": active_year["label"],
        }
    }


@router.post("/login", dependencies=[Depends(rate_limit_login)])
def login(req: LoginRequest):
    email_clean = req.email.strip().lower()

    with get_db() as cur:
        cur.execute("""
            SELECT id, full_name, email, password_hash, role, is_active, token_version, must_change_password
            FROM users
            WHERE LOWER(email) = %s;
        """, (email_clean,))
        user = cur.fetchone()

    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if user.get("is_active") in (False, 0):
        raise HTTPException(status_code=403, detail="Your account has been deactivated. Contact the Placement Officer.")

    password_check = user.get("password_hash")
    if not password_check or not verify_password(req.password, password_check):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token(user["id"], user["email"], user["role"], user.get("token_version", 1))
    return {
        "token": token,
        "user": {
            "id": str(user["id"]),
            "name": user["full_name"],
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"],
            "must_change_password": bool(user.get("must_change_password")),
        }
    }


@router.post("/logout")
def logout(current_user: dict = Depends(get_current_user)):
    """Revoke all active JWT tokens for the current user by bumping token_version."""
    with get_db() as cur:
        cur.execute("""
            UPDATE users
            SET token_version = COALESCE(token_version, 1) + 1
            WHERE id = %s;
        """, (current_user["id"],))
    return {"status": "success", "message": "Session revoked."}


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)):
    active_year = None
    record = None
    with get_db() as cur:
        try:
            active_year = get_active_academic_year(cur)
            if current_user.get("role") == "student":
                record = get_student_academic_record(cur, current_user["id"], active_year["id"])
        except Exception:
            pass

    return {
        "status": "success",
        "data": {
            "id": str(current_user["id"]),
            "full_name": current_user["full_name"],
            "email": current_user["email"],
            "role": current_user["role"],
            "must_change_password": bool(current_user.get("must_change_password")),
            "resume_link": current_user.get("resume_link") or "",
            "batch_year": (record.get("batch_year") if record else None) or current_user.get("batch_year") or 0,
            "active_academic_year": active_year["label"] if active_year else None,
            "academic_year_id": active_year["id"] if active_year else None,
            "verification_status": record.get("verification_status") if record else None,
        }
    }


@router.patch("/update-password")
def update_password(req: UpdatePasswordRequest, current_user: dict = Depends(get_current_user)):
    if not req.newPassword or len(req.newPassword) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")

    with get_db() as cur:
        cur.execute("SELECT password_hash FROM users WHERE id = %s;", (current_user["id"],))
        u = cur.fetchone()
        if not u or not verify_password(req.currentPassword, u.get("password_hash")):
            raise HTTPException(status_code=400, detail="Incorrect current password")

        new_hash = hash_password(req.newPassword)
        cur.execute("""
            UPDATE users
            SET password_hash = %s,
                must_change_password = FALSE,
                token_version = COALESCE(token_version, 1) + 1
            WHERE id = %s;
        """, (new_hash, current_user["id"]))
        cur.execute("SELECT token_version FROM users WHERE id = %s;", (current_user["id"],))
        new_tv = cur.fetchone()["token_version"]

    new_token = create_access_token(current_user["id"], current_user["email"], current_user["role"], new_tv)
    return {
        "status": "success",
        "message": "Password updated successfully!",
        "token": new_token,
    }


@router.post("/forgot-password", dependencies=[Depends(rate_limit_forgot_pw)])
def forgot_password(req: ForgotPasswordRequest):
    if not EMAIL_USER or not EMAIL_PASS:
        raise HTTPException(
            status_code=503,
            detail="Email password reset is not configured on this server. Please contact the Placement Officer (Admin) to reset your password."
        )

    email_clean = req.email.strip().lower()
    reset_token = None
    with get_db() as cur:
        cur.execute("SELECT id, is_active FROM users WHERE LOWER(email) = %s;", (email_clean,))
        user = cur.fetchone()
        if user and user.get("is_active") not in (False, 0):
            reset_token = uuid.uuid4().hex
            expiry = to_utc_naive(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1))
            cur.execute("""
                UPDATE users
                SET reset_token = %s, reset_token_expiry = %s
                WHERE id = %s;
            """, (reset_token, expiry, user["id"]))

    if reset_token:
        reset_link = f"{APP_URL}/reset-password.html?token={reset_token}"
        send_reset_email(email_clean, reset_link)

    return {"message": "If an active account exists for that email, a password reset link has been sent."}


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    if not req.newPassword or len(req.newPassword) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    now = datetime.datetime.now(datetime.timezone.utc)
    with get_db() as cur:
        cur.execute("""
            SELECT id, reset_token_expiry
            FROM users
            WHERE reset_token = %s;
        """, (req.token,))
        user = cur.fetchone()

        if not user:
            raise HTTPException(status_code=400, detail="Invalid reset token")

        expiry = user.get("reset_token_expiry")
        if expiry:
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=datetime.timezone.utc)
            if expiry < now:
                raise HTTPException(status_code=400, detail="Reset token has expired")

        new_hash = hash_password(req.newPassword)
        cur.execute("""
            UPDATE users
            SET password_hash = %s,
                reset_token = NULL,
                reset_token_expiry = NULL,
                must_change_password = FALSE,
                token_version = COALESCE(token_version, 1) + 1
            WHERE id = %s;
        """, (new_hash, user["id"]))

    return {"message": "Password reset successful. Please login with your new password."}
