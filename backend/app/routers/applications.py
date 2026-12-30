import json
import uuid
import datetime
import logging
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_json_col, to_utc_naive
from app.auth import require_admin, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    resolve_academic_year,
    get_year_policy,
    get_student_academic_record,
    get_student_offers_count,
    get_student_assessment_summary,
    evaluate_student_drive_eligibility,
    log_audit,
    create_notification,
)

logger = logging.getLogger("placement-tracker.routers.applications")
router = APIRouter(prefix="/api", tags=["applications"])

VALID_TRANSITIONS = {
    "Applied": {"Shortlisted", "Offered", "Rejected"},
    "Shortlisted": {"Offered", "Rejected"},
    "Offered": {"Offer Declined / Revoked"},
    "Rejected": set(),
    "Offer Declined / Revoked": set(),
}


class ApplyRequest(BaseModel):
    company_id: str


class UpdateStatusRequest(BaseModel):
    status: str
    reason: str | None = None
    outcome: Literal["Declined", "Revoked"] | None = None


def build_resume_snapshot(cur, user_id: str, academic_record: dict) -> dict:
    """Capture a frozen snapshot of student marks, skills, and built resume at application time (Loophole 3.4)."""
    cur.execute("""
        SELECT full_name, email, skills, verified_skills
        FROM users
        WHERE id = %s;
    """, (str(user_id),))
    u = cur.fetchone() or {}

    cur.execute("SELECT * FROM student_resumes WHERE user_id = %s;", (str(user_id),))
    res = cur.fetchone()

    resume_data = {}
    if res:
        resume_data = {
            "headline": res.get("headline"),
            "career_objective": res.get("career_objective"),
            "phone": res.get("phone"),
            "linkedin_url": res.get("linkedin_url"),
            "github_url": res.get("github_url"),
            "portfolio_url": res.get("portfolio_url"),
            "projects": parse_json_col(res.get("projects"), []),
            "experience": parse_json_col(res.get("experience"), []),
            "certifications": parse_json_col(res.get("certifications"), []),
            "achievements": parse_json_col(res.get("achievements"), []),
            "selected_template": res.get("selected_template") or "ats-classic",
        }

    return {
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "student_name": u.get("full_name"),
        "email": u.get("email"),
        "verified_skills": parse_skills(u.get("verified_skills")),
        "self_reported_skills": parse_skills(u.get("skills"))[:15],
        "academics": {
            "branch_code": academic_record.get("branch_code"),
            "branch_name": academic_record.get("branch_name"),
            "study_year": academic_record.get("study_year"),
            "is_dse": bool(academic_record.get("is_dse")),
            "batch_year": academic_record.get("batch_year"),
            "roll_number": academic_record.get("roll_number"),
            "tenth_pct": float(academic_record["tenth_pct"]) if academic_record.get("tenth_pct") is not None else None,
            "twelfth_pct": float(academic_record["twelfth_pct"]) if academic_record.get("twelfth_pct") is not None else None,
            "diploma_pct": float(academic_record["diploma_pct"]) if academic_record.get("diploma_pct") is not None else None,
            "aggregate_pct": float(academic_record["aggregate_pct"]) if academic_record.get("aggregate_pct") is not None else None,
            "cgpa": float(academic_record["cgpa"]) if academic_record.get("cgpa") is not None else None,
            "active_atkt_count": academic_record.get("active_atkt_count"),
            "verification_status": academic_record.get("verification_status"),
        },
        "resume": resume_data,
    }


@router.post("/applications", status_code=status.HTTP_201_CREATED)
def apply_internship(
    req: ApplyRequest,
    current_user: dict = Depends(require_student),
):
    try:
        internship_id = uuid.UUID(req.company_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid company_id format")

    with get_db() as cur:
        active_year = get_active_academic_year(cur)

        cur.execute("SELECT * FROM internships WHERE id = %s;", (str(internship_id),))
        internship = cur.fetchone()
        if not internship:
            raise HTTPException(status_code=404, detail="Internship/drive not found")
        if not internship.get("is_active", True):
            raise HTTPException(status_code=400, detail="This drive is no longer accepting applications.")
        if internship.get("academic_year_id") and str(internship["academic_year_id"]) != active_year["id"]:
            raise HTTPException(status_code=400, detail="This drive does not belong to the active academic year.")
        if internship.get("deadline") and internship["deadline"] < datetime.date.today():
            raise HTTPException(status_code=400, detail="Application deadline has passed for this drive.")

        # Lock student's academic record row FOR UPDATE to prevent race conditions (Loophole 1.1)
        student_record = get_student_academic_record(
            cur, current_user["id"], active_year["id"], lock_for_update=True
        )
        policy = get_year_policy(cur, active_year["id"])
        offers_count = get_student_offers_count(cur, current_user["id"], active_year["id"])
        assessment_summary = get_student_assessment_summary(cur, current_user["id"], active_year["id"])

        elig = evaluate_student_drive_eligibility(
            student_record=student_record,
            policy=policy,
            internship=dict(internship),
            assessment_summary=assessment_summary,
            offers_count=offers_count,
            override=False,
        )
        if not elig["eligible"]:
            raise HTTPException(status_code=400, detail="; ".join(elig["reasons"]))

        # Check duplicate application
        cur.execute("""
            SELECT id FROM applications
            WHERE user_id = %s AND internship_id = %s;
        """, (str(current_user["id"]), str(internship_id)))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="You have already applied to this internship!")

        snapshot = build_resume_snapshot(cur, current_user["id"], student_record)
        new_id = str(uuid.uuid4())
        now = datetime.datetime.now(datetime.timezone.utc)
        now_naive = to_utc_naive(now)
        cur.execute("""
            INSERT INTO applications (
                id, user_id, internship_id, status, applied_at, resume_snapshot
            )
            VALUES (%s, %s, %s, 'Applied', %s, %s);
        """, (new_id, str(current_user["id"]), str(internship_id), now_naive, json.dumps(snapshot, default=str)))
        saved = {
            "id": new_id,
            "user_id": str(current_user["id"]),
            "internship_id": str(internship_id),
            "status": "Applied",
            "applied_at": now,
            "ai_reason": "",
        }

    return {
        "status": "success",
        "data": {
            "id": str(saved["id"]),
            "user_id": str(saved["user_id"]),
            "internship_id": str(saved["internship_id"]),
            "status": saved["status"],
            "applied_at": saved["applied_at"].isoformat() if saved.get("applied_at") else None,
            "admin_reason": saved.get("ai_reason") or ""
        }
    }


@router.get("/applications/my")
def get_my_applications(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        active_year = get_active_academic_year(cur)
        cur.execute("""
            SELECT a.id, a.internship_id, a.status, a.applied_at, a.ai_reason,
                   a.is_admin_override, a.override_reason,
                   i.company_name, i.role_title
            FROM applications a
            JOIN internships i ON a.internship_id = i.id
            WHERE a.user_id = %s AND i.academic_year_id = %s
            ORDER BY a.applied_at DESC;
        """, (str(current_user["id"]), active_year["id"]))
        rows = cur.fetchall()

    formatted = []
    for r in rows:
        applied_str = r["applied_at"].isoformat() if r.get("applied_at") else None
        formatted.append({
            "id": str(r["id"]),
            "internship_id": str(r["internship_id"]),
            "status": r["status"],
            "applied_at": applied_str,
            "admin_reason": r.get("ai_reason") or "",
            "is_admin_override": bool(r.get("is_admin_override")),
            "override_reason": r.get("override_reason") or "",
            "company_name": r.get("company_name"),
            "role": r.get("role_title")
        })

    return {"status": "success", "data": formatted}


@router.delete("/applications/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_application(
    app_id: str,
    current_user: dict = Depends(require_student),
):
    """PRD 4.2 Withdrawal Lock: students can only withdraw when status == 'Applied'."""
    try:
        a_id = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format")

    with get_db() as cur:
        cur.execute("""
            SELECT id, status FROM applications
            WHERE id = %s AND user_id = %s
            FOR UPDATE;
        """, (str(a_id), str(current_user["id"])))
        app_row = cur.fetchone()

        if not app_row:
            raise HTTPException(status_code=404, detail="Application not found or unauthorized")

        if app_row["status"] != "Applied":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot withdraw an application once status is '{app_row['status']}'."
            )

        cur.execute("DELETE FROM applications WHERE id = %s;", (str(a_id),))

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/applications/admin-view")
def get_admin_applications(
    academic_year_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    current_user: dict = Depends(require_admin),
):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        cur.execute("""
            SELECT COUNT(*) AS total
            FROM applications a
            JOIN internships i ON a.internship_id = i.id
            WHERE i.academic_year_id = %s;
        """, (year["id"],))
        total = int(cur.fetchone()["total"] or 0)

        offset = (page - 1) * page_size
        cur.execute("""
            SELECT a.id, a.user_id, a.status, a.applied_at, a.ai_reason,
                   a.is_admin_override, a.override_reason, a.resume_snapshot,
                   u.full_name AS student_name, u.email AS student_email,
                   u.verified_skills,
                   i.company_name, i.role_title, i.stipend, i.type, p.status AS placement_status,
                   p.selection_date,
                   sar.study_year, sar.aggregate_pct, sar.cgpa,
                   b.code AS branch_code
            FROM applications a
            JOIN users u ON a.user_id = u.id
            JOIN internships i ON a.internship_id = i.id
            LEFT JOIN placement_records p ON p.application_id = a.id
            LEFT JOIN student_academic_records sar
                ON sar.user_id = u.id AND sar.academic_year_id = i.academic_year_id
            LEFT JOIN branches b ON b.id = sar.branch_id
            WHERE i.academic_year_id = %s
            ORDER BY a.applied_at DESC
            LIMIT %s OFFSET %s;
        """, (year["id"], page_size, offset))
        rows = cur.fetchall()

    formatted = []
    for r in rows:
        applied_str = r["applied_at"].isoformat() if r.get("applied_at") else None
        formatted.append({
            "id": str(r["id"]),
            "user_id": str(r["user_id"]),
            "status": r["status"],
            "applied_at": applied_str,
            "admin_reason": r.get("ai_reason") or "",
            "is_admin_override": bool(r.get("is_admin_override")),
            "override_reason": r.get("override_reason") or "",
            "has_resume_snapshot": bool(r.get("resume_snapshot")),
            "placement_status": r.get("placement_status"),
            "placement_complete": bool(r.get("selection_date")),
            "student_name": r.get("student_name"),
            "student_email": r.get("student_email"),
            "branch_code": r.get("branch_code") or "",
            "study_year": r.get("study_year"),
            "aggregate_pct": float(r["aggregate_pct"]) if r.get("aggregate_pct") is not None else None,
            "cgpa": float(r["cgpa"]) if r.get("cgpa") is not None else None,
            "verified_skills": parse_skills(r.get("verified_skills")),
            "company_name": r.get("company_name"),
            "role_title": r.get("role_title"),
            "stipend": r.get("stipend") or "",
            "type": r.get("type") or "Internship"
        })

    total_pages = max(1, (total + page_size - 1) // page_size)
    return {
        "status": "success",
        "academic_year": year,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "data": formatted,
    }


@router.put("/applications/{app_id}/status")
def update_application_status(
    app_id: str,
    req: UpdateStatusRequest,
    current_user: dict = Depends(require_admin),
):
    valid_statuses = ["Applied", "Shortlisted", "Offered", "Rejected", "Offer Declined / Revoked"]
    if req.status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}"
        )

    try:
        a_id = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format")

    with get_db() as cur:
        cur.execute("""
            SELECT a.*, i.academic_year_id, i.company_name, i.role_title, i.package_lpa, i.location
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE a.id = %s
            FOR UPDATE;
        """, (str(a_id),))
        app_row = cur.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Application not found")

        old_status = app_row["status"]
        new_status = req.status
        year_id = str(app_row["academic_year_id"]) if app_row.get("academic_year_id") else get_active_academic_year(cur)["id"]

        if new_status == old_status:
            raise HTTPException(status_code=400, detail=f"Application is already '{new_status}'.")

        allowed_next = VALID_TRANSITIONS.get(old_status, set())
        if new_status not in allowed_next:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status transition from '{old_status}' to '{new_status}'."
            )

        if new_status == "Offer Declined / Revoked" and not (req.reason and req.reason.strip()):
            raise HTTPException(
                status_code=400,
                detail="An Admin reason is required when marking an Offered application as 'Offer Declined / Revoked'."
            )

        # Lock student academic record FOR UPDATE before offer cap check (Loophole 1.1)
        get_student_academic_record(cur, str(app_row["user_id"]), year_id, lock_for_update=True)

        if new_status == "Offered":
            cur.execute("""
                SELECT id FROM placement_records WHERE user_id=%s AND academic_year_id=%s
                AND application_id IS NULL AND company_name=%s AND role_title=%s
                AND status IN ('Offered','Accepted','Joined')
            """, (app_row["user_id"], year_id, app_row["company_name"], app_row["role_title"]))
            if cur.fetchone():
                raise HTTPException(409, "This offer is already recorded in Placements.")
            policy = get_year_policy(cur, year_id)
            max_offers = int(policy.get("max_offers_per_student") or 2)
            offers_count = get_student_offers_count(cur, str(app_row["user_id"]), year_id)
            if offers_count >= max_offers:
                raise HTTPException(
                    status_code=400,
                    detail=f"Student already holds {offers_count}/{max_offers} offers in this academic year. Cannot grant another offer."
                )

        cur.execute("""
            UPDATE applications
            SET status = %s, ai_reason = %s
            WHERE id = %s;
        """, (new_status, (req.reason or "").strip(), str(a_id)))
        cur.execute("""
            SELECT id, user_id, internship_id, status, applied_at, ai_reason
            FROM applications WHERE id = %s;
        """, (str(a_id),))
        updated = cur.fetchone()

        if new_status == "Offered":
            cur.execute("""
                INSERT INTO placement_records
                    (id, academic_year_id, user_id, application_id, company_name, role_title,
                     package_lpa, location, source, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'On campus','Offered')
            """, (str(a_id), year_id, app_row["user_id"], str(a_id), app_row["company_name"],
                  app_row["role_title"], app_row["package_lpa"] or None, app_row["location"]))
        elif new_status == "Offer Declined / Revoked":
            cur.execute("""
                UPDATE placement_records SET status=%s, closure_reason=%s, revision=revision+1
                WHERE application_id=%s AND status IN ('Offered','Accepted')
            """, (req.outcome or "Declined / revoked", req.reason.strip(), str(a_id)))
            if not cur.rowcount:
                raise HTTPException(409, "This placement is already closed or the student has joined.")

        log_audit(
            cur, year_id, "application", str(a_id), "APPLICATION_STATUS_CHANGE",
            {"status": old_status}, {"status": new_status, "outcome": req.outcome}, str(current_user["id"]),
            reason=(req.reason or "").strip() or None
        )

        reason_note = f" — {(req.reason or '').strip()}" if (req.reason or "").strip() else ""
        create_notification(
            cur,
            str(app_row["user_id"]),
            f"Application Update: {app_row.get('company_name')} ({new_status})",
            f"Your application for {app_row.get('role_title')} at {app_row.get('company_name')} is now '{new_status}'{reason_note}.",
            "Placement Drive",
        )

    return {
        "status": "success",
        "data": {
            "id": str(updated["id"]),
            "user_id": str(updated["user_id"]),
            "internship_id": str(updated["internship_id"]),
            "status": updated["status"],
            "admin_reason": updated.get("ai_reason") or ""
        }
    }


@router.get("/stats/dashboard")
def get_dashboard_stats(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        active_year = get_active_academic_year(cur)
        policy = get_year_policy(cur, active_year["id"])
        record = get_student_academic_record(cur, current_user["id"], active_year["id"])

        cur.execute("""
            SELECT a.status
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE a.user_id = %s AND i.academic_year_id = %s;
        """, (str(current_user["id"]), active_year["id"]))
        apps = cur.fetchall()

        cur.execute("SELECT id FROM student_resumes WHERE user_id = %s;", (current_user["id"],))
        has_resume = bool(cur.fetchone())
        offered = get_student_offers_count(cur, current_user["id"], active_year["id"])

    total = len(apps)
    shortlisted = sum(1 for a in apps if (a.get("status") or "").lower() == "shortlisted")
    rejected = sum(1 for a in apps if (a.get("status") or "").lower() == "rejected")

    verified_count = len(current_user.get("verified_skills") or [])
    is_marks_verified = bool(record and record.get("verification_status") == "Verified" and record.get("marks_locked"))
    consent_signed = bool(record and record.get("consent_signed"))

    # Profile Strength out of 100:
    # 25 pts Exam Verified + 20 pts Consent Signed + 25 pts In-Portal Resume Built + 30 pts Verified Skills (up to 5 skills * 6)
    profile_score = 0
    if is_marks_verified:
        profile_score += 25
    if consent_signed:
        profile_score += 20
    if has_resume:
        profile_score += 25
    profile_score += min(verified_count * 6, 30)
    profile_score = min(profile_score, 100)

    return {
        "status": "success",
        "data": {
            "total": total,
            "shortlisted": shortlisted,
            "offered": offered,
            "maxOffers": int(policy.get("max_offers_per_student") or 2),
            "rejected": rejected,
            "verifiedSkills": verified_count,
            "profileScore": profile_score,
            "marksVerified": is_marks_verified,
            "consentSigned": consent_signed,
            "hasResume": has_resume,
        }
    }
