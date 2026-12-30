import json
import uuid
import logging
from unicodedata import category
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_json_col, to_json
from app.auth import require_admin, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    resolve_academic_year,
    get_student_academic_record,
)
from app.services.pdf_service import generate_ats_resume_pdf

logger = logging.getLogger("placement-tracker.routers.resume")
router = APIRouter(prefix="/api/resume", tags=["resume"])

MAX_SELF_REPORTED_SKILLS = 15


class ResumeUpdateRequest(BaseModel):
    headline: str | None = None
    career_objective: str | None = None
    phone: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    projects: list[dict] = []
    experience: list[dict] = []
    certifications: list[dict] = []
    achievements: list[dict] = []
    skills: list[str] = []
    selected_template: str = "ats-classic"


def _assemble_resume_payload(cur, user_id: str, academic_year_id: str | None = None, application_id: str | None = None) -> dict:
    # Loophole 3.4: When viewing a historical application, return the frozen snapshot!
    if application_id:
        try:
            a_uuid = str(uuid.UUID(application_id))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid application_id.")
        cur.execute("""
            SELECT a.resume_snapshot, i.academic_year_id, ay.label AS year_label
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            LEFT JOIN academic_years ay ON ay.id = i.academic_year_id
            WHERE a.id = %s AND a.user_id = %s;
        """, (a_uuid, str(user_id)))
        app_row = cur.fetchone()
        snap = parse_json_col(app_row.get("resume_snapshot")) if app_row else None
        if snap:
            return {
                "user_id": str(user_id),
                "full_name": snap.get("student_name") or "Student",
                "email": snap.get("email") or "",
                "academic_year": app_row.get("year_label") or "",
                "verified_skills": snap.get("verified_skills") or [],
                "self_reported_skills": snap.get("self_reported_skills") or [],
                "academics": snap.get("academics") or {},
                "resume": snap.get("resume") or {},
                "selected_template": (snap.get("resume") or {}).get("selected_template") or "ats-classic",
                "from_snapshot": True,
            }

    year = resolve_academic_year(cur, academic_year_id)
    cur.execute("SELECT id, full_name, email, skills, verified_skills FROM users WHERE id = %s;", (str(user_id),))
    u = cur.fetchone()
    if not u:
        raise HTTPException(status_code=404, detail="Student not found.")

    rec = get_student_academic_record(cur, str(user_id), year["id"])
    cur.execute("SELECT * FROM student_resumes WHERE user_id = %s;", (str(user_id),))
    res = cur.fetchone() or {}

    acad = {}
    if rec:
        acad = {
            "branch_code": rec.get("branch_code") or "",
            "branch_name": rec.get("branch_name") or "",
            "study_year": rec.get("study_year"),
            "is_dse": bool(rec.get("is_dse")),
            "batch_year": rec.get("batch_year"),
            "roll_number": rec.get("roll_number") or "",
            "tenth_pct": float(rec["tenth_pct"]) if rec.get("tenth_pct") is not None else None,
            "twelfth_pct": float(rec["twelfth_pct"]) if rec.get("twelfth_pct") is not None else None,
            "diploma_pct": float(rec["diploma_pct"]) if rec.get("diploma_pct") is not None else None,
            "aggregate_pct": float(rec["aggregate_pct"]) if rec.get("aggregate_pct") is not None else None,
            "cgpa": float(rec["cgpa"]) if rec.get("cgpa") is not None else None,
            "active_atkt_count": rec.get("active_atkt_count"),
            "verification_status": rec.get("verification_status") or "Pending",
            "marks_locked": bool(rec.get("marks_locked")),
        }

    resume_obj = {
        "headline": res.get("headline") or "",
        "career_objective": res.get("career_objective") or "",
        "phone": res.get("phone") or "",
        "linkedin_url": res.get("linkedin_url") or "",
        "github_url": res.get("github_url") or "",
        "portfolio_url": res.get("portfolio_url") or "",
        "projects": parse_json_col(res.get("projects"), []),
        "experience": parse_json_col(res.get("experience"), []),
        "certifications": parse_json_col(res.get("certifications"), []),
        "achievements": parse_json_col(res.get("achievements"), []),
        "selected_template": res.get("selected_template") or "ats-classic",
        "updated_at": res["updated_at"].isoformat() if res.get("updated_at") else None,
    }

    return {
        "user_id": str(user_id),
        "full_name": u["full_name"],
        "email": u["email"],
        "academic_year": year["label"],
        "verified_skills": parse_skills(u.get("verified_skills")),
        "self_reported_skills": parse_skills(u.get("skills")),
        "academics": acad,
        "resume": resume_obj,
        "selected_template": resume_obj["selected_template"],
        "from_snapshot": False,
    }


@router.get("/me")
def get_my_resume(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        payload = _assemble_resume_payload(cur, current_user["id"])
    return {"status": "success", "data": payload}


@router.put("/me")
def update_my_resume(req: ResumeUpdateRequest, current_user: dict = Depends(require_student)):
    valid_templates = ("ats-classic", "ats-modern", "ats-compact")
    tpl = req.selected_template if req.selected_template in valid_templates else "ats-classic"

    # Deduplicate skills preserving order; cap unverified/self-reported skills at MAX_SELF_REPORTED_SKILLS (Loophole 1.5)
    seen = set()
    cleaned_skills = []
    for s in req.skills:
        st = (s or "").strip()
        if st and st.lower() not in seen:
            seen.add(st.lower())
            cleaned_skills.append(st)

    existing_verified = current_user.get("verified_skills") or []
    cleaned_lower = {s.lower() for s in cleaned_skills}
    retained_verified = [v for v in existing_verified if v.lower() in cleaned_lower]
    verified_lower = {v.lower() for v in retained_verified}

    unverified_only = [s for s in cleaned_skills if s.lower() not in verified_lower]
    if len(unverified_only) > MAX_SELF_REPORTED_SKILLS:
        raise HTTPException(
            status_code=400,
            detail=f"You can list up to {MAX_SELF_REPORTED_SKILLS} unverified self-reported skills. Verify skills via AI Quiz to add more!"
        )

    with get_db() as cur:
        cur.execute("""
            INSERT INTO student_resumes (
                id, user_id, headline, career_objective, phone,
                linkedin_url, github_url, portfolio_url,
                projects, experience, certifications, achievements,
                selected_template, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                headline = VALUES(headline),
                career_objective = VALUES(career_objective),
                phone = VALUES(phone),
                linkedin_url = VALUES(linkedin_url),
                github_url = VALUES(github_url),
                portfolio_url = VALUES(portfolio_url),
                projects = VALUES(projects),
                experience = VALUES(experience),
                certifications = VALUES(certifications),
                achievements = VALUES(achievements),
                selected_template = VALUES(selected_template),
                updated_at = NOW();
        """, (
            str(uuid.uuid4()),
            current_user["id"],
            (req.headline or "").strip(),
            (req.career_objective or "").strip(),
            (req.phone or "").strip(),
            (req.linkedin_url or "").strip(),
            (req.github_url or "").strip(),
            (req.portfolio_url or "").strip(),
            json.dumps(req.projects),
            json.dumps(req.experience),
            json.dumps(req.certifications),
            json.dumps(req.achievements),
            tpl,
        ))

        cur.execute("""
            UPDATE users
            SET skills = %s, verified_skills = %s
            WHERE id = %s;
        """, (to_json(cleaned_skills), to_json(retained_verified), current_user["id"]))

        payload = _assemble_resume_payload(cur, current_user["id"])

    return {"status": "success", "message": "Resume saved successfully.", "data": payload}


def _resume_pdf_response(payload):
    safe_name = "".join(
        c if c.isalnum() or c in ("-", "_") or category(c).startswith("M") else "_"
        for c in payload["full_name"]
    )
    filename = safe_name + "_ATS_Resume.pdf"
    ascii_name = "".join(c if c.isascii() else "_" for c in safe_name).strip("_")
    fallback = (ascii_name or "Student") + "_ATS_Resume.pdf"
    return Response(
        content=generate_ats_resume_pdf(payload),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(filename, safe="")}',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/me/pdf")
def download_my_resume_pdf(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        payload = _assemble_resume_payload(cur, current_user["id"])
    return _resume_pdf_response(payload)


@router.get("/student/{user_id}")
def admin_view_student_resume(
    user_id: str,
    academic_year_id: str | None = Query(None),
    application_id: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    try:
        u_id = str(uuid.UUID(user_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id.")
    with get_db() as cur:
        payload = _assemble_resume_payload(cur, u_id, academic_year_id=academic_year_id, application_id=application_id)
    return {"status": "success", "data": payload}


@router.get("/student/{user_id}/pdf")
def admin_download_student_resume_pdf(
    user_id: str,
    academic_year_id: str | None = Query(None),
    application_id: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    try:
        u_id = str(uuid.UUID(user_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id.")
    with get_db() as cur:
        payload = _assemble_resume_payload(cur, u_id, academic_year_id=academic_year_id, application_id=application_id)
    return _resume_pdf_response(payload)
