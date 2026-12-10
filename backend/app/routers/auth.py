import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.config import APP_URL
from app.database import get_db
from app.auth import (
    hash_password, verify_password, create_access_token,
    get_current_user
)
from app.services.email_service import send_reset_email
from app.services.eligibility_service import get_active_academic_year, get_student_academic_record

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


@router.post("/register")
def register(req: RegisterRequest):
    email_clean = req.email.strip().lower()
    if not req.full_name or not req.full_name.strip():
        raise HTTPException(status_code=400, detail="Full name is required.")
    if not email_clean or "@" not in email_clean:
        raise HTTPException(status_code=400, detail="A valid email address is required.")
    if not req.password or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    if req.study_year not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="study_year must be 1, 2, 3, or 4.")

    with get_db() as cur:
        cur.execute("SELECT id FROM public.users WHERE lower(email) = %s;", (email_clean,))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="User already exists")

        # Validate branch_id if provided, otherwise default to first active branch
        branch_id = None
        branch_code = None
        if req.branch_id:
            try:
                b_uuid = str(uuid.UUID(req.branch_id))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid branch_id format.")
            cur.execute("SELECT id, code FROM public.branches WHERE id = %s AND is_active = TRUE;", (b_uuid,))
            b_row = cur.fetchone()
            if not b_row:
                raise HTTPException(status_code=400, detail="Selected branch does not exist or is inactive.")
            branch_id = str(b_row["id"])
            branch_code = b_row["code"]
        else:
            cur.execute("SELECT id, code FROM public.branches WHERE is_active = TRUE ORDER BY code ASC LIMIT 1;")
            b_row = cur.fetchone()
            if b_row:
                branch_id = str(b_row["id"])
                branch_code = b_row["code"]

        active_year = get_active_academic_year(cur)

        hashed = hash_password(req.password)
        new_id = str(uuid.uuid4())
        now = datetime.datetime.now(datetime.timezone.utc)

        # Public registration is strictly locked to 'student' role
        cur.execute("""
            INSERT INTO public.users (
                id, full_name, email, password_hash, role,
                batch_year, department, created_at, skills, verified_skills
            )
            VALUES (%s, %s, %s, %s, 'student', %s, %s, %s, %s, %s)
            RETURNING id, full_name, email, role;
        """, (
            new_id, req.full_name.strip(), email_clean, hashed,
            req.batch_year or 0, branch_code, now, [], []
        ))
        new_user = cur.fetchone()

        # Auto-enroll in currently active Academic Year with NULL marks & NULL active_atkt_count (Loophole 2.2)
        cur.execute("""
            INSERT INTO public.student_academic_records (
                user_id, academic_year_id, branch_id, study_year, is_dse,
                batch_year, roll_number, verification_status, marks_locked
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'Pending', FALSE);
        """, (
            new_id, active_year["id"], branch_id, req.study_year, bool(req.is_dse),
            req.batch_year, (req.roll_number or "").strip() or None
        ))

    token = create_access_token(new_user["id"], new_user["email"], new_user["role"])
    return {
        "token": token,
        "user": {
            "id": str(new_user["id"]),
            "full_name": new_user["full_name"],
            "email": new_user["email"],
            "role": new_user["role"],
            "active_academic_year": active_year["label"],
        }
    }


@router.post("/login")
def login(req: LoginRequest):
    email_clean = req.email.strip().lower()

    with get_db() as cur:
        cur.execute("""
            SELECT id, full_name, email, password_hash, role
            FROM public.users
            WHERE lower(email) = %s;
        """, (email_clean,))
        user = cur.fetchone()

    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    password_check = user.get("password_hash")
    if not password_check or not verify_password(req.password, password_check):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token(user["id"], user["email"], user["role"])
    return {
        "token": token,
        "user": {
            "id": str(user["id"]),
            "name": user["full_name"],
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"]
        }
    }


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
        cur.execute("SELECT password_hash FROM public.users WHERE id = %s;", (current_user["id"],))
        u = cur.fetchone()
        if not u or not verify_password(req.currentPassword, u.get("password_hash")):
            raise HTTPException(status_code=400, detail="Incorrect current password")

        new_hash = hash_password(req.newPassword)
        cur.execute("UPDATE public.users SET password_hash = %s WHERE id = %s;", (new_hash, current_user["id"]))

    return {"status": "success", "message": "Password updated successfully!"}


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest):
    email_clean = req.email.strip().lower()
    reset_token = None
    with get_db() as cur:
        cur.execute("SELECT id FROM public.users WHERE lower(email) = %s;", (email_clean,))
        user = cur.fetchone()
        if user:
            reset_token = uuid.uuid4().hex
            expiry = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
            cur.execute("""
                UPDATE public.users
                SET reset_token = %s, reset_token_expiry = %s
                WHERE id = %s;
            """, (reset_token, expiry, user["id"]))

    if reset_token:
        reset_link = f"{APP_URL}/reset-password.html?token={reset_token}"
        send_reset_email(email_clean, reset_link)

    # Generic response prevents email enumeration
    return {"message": "If an account exists for that email, a password reset link has been sent."}


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    if not req.newPassword or len(req.newPassword) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    now = datetime.datetime.now(datetime.timezone.utc)
    with get_db() as cur:
        cur.execute("""
            SELECT id, reset_token_expiry
            FROM public.users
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
            UPDATE public.users
            SET password_hash = %s, reset_token = NULL, reset_token_expiry = NULL
            WHERE id = %s;
        """, (new_hash, user["id"]))

    return {"message": "Password reset successful."}
