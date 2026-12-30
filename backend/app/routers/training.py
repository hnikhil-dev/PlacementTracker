import uuid
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from app.database import get_db, parse_skills, to_json, parse_iso_dt_utc_naive
from app.auth import require_admin, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    resolve_academic_year,
    get_year_policy,
    get_student_academic_record,
    get_cohort_assessment_summaries,
    get_student_assessment_summary,
    compute_auto_training_needs,
    create_notification,
)

logger = logging.getLogger("placement-tracker.routers.training")
router = APIRouter(prefix="/api/training", tags=["training"])

VALID_CATEGORIES = ("Interview & Grooming", "English & Soft-Skills", "Aptitude", "Technical")
VALID_SESSION_STATUSES = ("Scheduled", "In Progress", "Completed", "Cancelled")
VALID_ATTENDANCE = ("Enrolled", "Attended", "Absent", "Completed")


class TrainingSessionRequest(BaseModel):
    academic_year_id: str | None = None
    title: str
    category: str
    trainer_name: str | None = None
    schedule_datetime: str | None = None
    venue: str | None = None
    description: str | None = None
    target_branches: list[str] = []
    status: str = "Scheduled"


class EnrollStudentsRequest(BaseModel):
    user_ids: list[str] = []
    auto_from_needs: bool = False


class UpdateEnrollmentRequest(BaseModel):
    attendance_status: str
    completion_remarks: str | None = None


def _build_needs_matrix(cur, year_id: str, policy: dict) -> list[dict]:
    cur.execute("""
        SELECT sar.*, u.full_name, u.email, u.verified_skills,
               b.code AS branch_code, b.name AS branch_name
        FROM student_academic_records sar
        JOIN users u ON u.id = sar.user_id
        LEFT JOIN branches b ON b.id = sar.branch_id
        WHERE sar.academic_year_id = %s
          AND u.role = 'student'
          AND sar.is_graduated = FALSE
        ORDER BY u.full_name ASC;
    """, (year_id,))
    students = cur.fetchall()
    summaries = get_cohort_assessment_summaries(cur, year_id)

    matrix = []
    for s in students:
        uid = str(s["user_id"])
        rec_dict = dict(s)
        asum = summaries.get(uid, {})
        needs = compute_auto_training_needs(
            rec_dict, policy, asum, parse_skills(s.get("verified_skills"))
        )
        if needs:
            matrix.append({
                "user_id": uid,
                "full_name": s["full_name"],
                "email": s["email"],
                "branch_code": s.get("branch_code") or "",
                "study_year": s.get("study_year"),
                "english_gradation": s.get("english_gradation") or "",
                "mock_pct": asum.get("mock_pct"),
                "language_pct": asum.get("language_pct"),
                "aptitude_avg": asum.get("aptitude_avg"),
                "needs": needs,
            })
    return matrix


@router.get("/needs")
def get_cohort_training_needs(
    academic_year_id: str | None = Query(None),
    category: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
        matrix = _build_needs_matrix(cur, year["id"], policy)

    if category:
        matrix = [
            row for row in matrix
            if any(n["category"] == category for n in row["needs"])
        ]

    return {"status": "success", "academic_year": year, "count": len(matrix), "data": matrix}


@router.get("/sessions")
def list_training_sessions(
    academic_year_id: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        cur.execute("""
            SELECT ts.*,
                   COUNT(te.id) AS enrolled_count,
                   COUNT(CASE WHEN te.attendance_status = 'Completed' THEN 1 END) AS completed_count
            FROM training_sessions ts
            LEFT JOIN training_enrollments te ON te.session_id = ts.id
            WHERE ts.academic_year_id = %s
            GROUP BY ts.id
            ORDER BY ts.schedule_datetime IS NULL ASC, ts.schedule_datetime DESC, ts.created_at DESC;
        """, (year["id"],))
        rows = cur.fetchall()

    return {
        "status": "success",
        "academic_year": year,
        "data": [
            {
                "id": str(r["id"]),
                "academic_year_id": str(r["academic_year_id"]),
                "title": r["title"],
                "category": r["category"],
                "trainer_name": r.get("trainer_name") or "",
                "schedule_datetime": r["schedule_datetime"].isoformat() if r.get("schedule_datetime") else None,
                "venue": r.get("venue") or "",
                "description": r.get("description") or "",
                "target_branches": parse_skills(r.get("target_branches")),
                "status": r["status"],
                "enrolled_count": int(r["enrolled_count"] or 0),
                "completed_count": int(r["completed_count"] or 0),
            }
            for r in rows
        ],
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_training_session(req: TrainingSessionRequest, current_user: dict = Depends(require_admin)):
    if req.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"category must be one of: {', '.join(VALID_CATEGORIES)}")
    if req.status not in VALID_SESSION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid session status.")

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        new_id = str(uuid.uuid4())
        cur.execute("""
            INSERT INTO training_sessions (
                id, academic_year_id, title, category, trainer_name,
                schedule_datetime, venue, description, target_branches, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """, (
            new_id, year["id"], req.title.strip(), req.category,
            (req.trainer_name or "").strip() or None,
            parse_iso_dt_utc_naive(req.schedule_datetime), (req.venue or "").strip() or None,
            (req.description or "").strip() or None,
            to_json([b.strip().upper() for b in req.target_branches if b.strip()]),
            req.status,
        ))

    return {"status": "success", "id": new_id, "message": "Training session created."}


@router.put("/sessions/{session_id}")
def update_training_session(session_id: str, req: TrainingSessionRequest, current_user: dict = Depends(require_admin)):
    if req.category not in VALID_CATEGORIES or req.status not in VALID_SESSION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid category or status.")
    try:
        s_id = str(uuid.UUID(session_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session_id.")

    with get_db() as cur:
        cur.execute("SELECT id FROM training_sessions WHERE id = %s;", (s_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Training session not found.")
        cur.execute("""
            UPDATE training_sessions
            SET title = %s, category = %s, trainer_name = %s, schedule_datetime = %s,
                venue = %s, description = %s, target_branches = %s, status = %s
            WHERE id = %s;
        """, (
            req.title.strip(), req.category, (req.trainer_name or "").strip() or None,
            parse_iso_dt_utc_naive(req.schedule_datetime), (req.venue or "").strip() or None,
            (req.description or "").strip() or None,
            to_json([b.strip().upper() for b in req.target_branches if b.strip()]),
            req.status, s_id,
        ))

    return {"status": "success", "message": "Training session updated."}


@router.get("/sessions/{session_id}/enrollments")
def list_session_enrollments(session_id: str, current_user: dict = Depends(require_admin)):
    try:
        s_id = str(uuid.UUID(session_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session_id.")

    with get_db() as cur:
        cur.execute("""
            SELECT te.*, u.full_name, u.email, b.code AS branch_code, sar.study_year
            FROM training_enrollments te
            JOIN training_sessions ts ON ts.id = te.session_id
            JOIN users u ON u.id = te.user_id
            LEFT JOIN student_academic_records sar
                ON sar.user_id = te.user_id AND sar.academic_year_id = ts.academic_year_id
            LEFT JOIN branches b ON b.id = sar.branch_id
            WHERE te.session_id = %s
            ORDER BY u.full_name ASC;
        """, (s_id,))
        rows = cur.fetchall()

    return {
        "status": "success",
        "data": [
            {
                "id": str(r["id"]),
                "user_id": str(r["user_id"]),
                "full_name": r["full_name"],
                "email": r["email"],
                "branch_code": r.get("branch_code") or "",
                "study_year": r.get("study_year"),
                "assignment_source": r["assignment_source"],
                "trigger_reason": r.get("trigger_reason") or "",
                "attendance_status": r["attendance_status"],
                "completion_remarks": r.get("completion_remarks") or "",
                "updated_at": r["updated_at"].isoformat() if r.get("updated_at") else None,
            }
            for r in rows
        ],
    }


@router.post("/sessions/{session_id}/enroll")
def enroll_students_in_session(
    session_id: str,
    req: EnrollStudentsRequest,
    current_user: dict = Depends(require_admin),
):
    try:
        s_id = str(uuid.UUID(session_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session_id.")

    enrolled = 0
    with get_db() as cur:
        cur.execute("SELECT * FROM training_sessions WHERE id = %s;", (s_id,))
        sess = cur.fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Training session not found.")

        year_id = str(sess["academic_year_id"])
        targets: list[tuple[str, str, str]] = []  # (user_id, source, reason)

        if req.auto_from_needs:
            policy = get_year_policy(cur, year_id)
            matrix = _build_needs_matrix(cur, year_id, policy)
            target_branches = {b.upper() for b in parse_skills(sess.get("target_branches"))}
            for row in matrix:
                if target_branches and (row["branch_code"] or "").upper() not in target_branches:
                    continue
                for n in row["needs"]:
                    if n["category"] == sess["category"]:
                        targets.append((row["user_id"], "Auto", n["reason"]))
                        break

        for uid in req.user_ids:
            try:
                targets.append((str(uuid.UUID(uid)), "Admin", "Enrolled by Placement Admin"))
            except ValueError:
                continue

        for uid, src, reason in targets:
            cur.execute("""
                INSERT IGNORE INTO training_enrollments (id, session_id, user_id, assignment_source, trigger_reason)
                VALUES (%s, %s, %s, %s, %s);
            """, (str(uuid.uuid4()), s_id, uid, src, reason))
            if cur.rowcount > 0:
                enrolled += 1
                create_notification(
                    cur,
                    uid,
                    f"Training Assigned: {sess['title']}",
                    f"You have been enrolled in '{sess['title']}' ({sess['category']}). Reason: {reason}",
                    "Training",
                )

    return {"status": "success", "enrolled_count": enrolled}


@router.put("/enrollments/{enrollment_id}")
def update_training_enrollment(
    enrollment_id: str,
    req: UpdateEnrollmentRequest,
    current_user: dict = Depends(require_admin),
):
    if req.attendance_status not in VALID_ATTENDANCE:
        raise HTTPException(status_code=400, detail=f"attendance_status must be one of: {', '.join(VALID_ATTENDANCE)}")
    try:
        e_id = str(uuid.UUID(enrollment_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid enrollment_id.")

    with get_db() as cur:
        cur.execute("SELECT id FROM training_enrollments WHERE id = %s;", (e_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Training enrollment not found.")
        cur.execute("""
            UPDATE training_enrollments
            SET attendance_status = %s,
                completion_remarks = %s,
                updated_at = NOW()
            WHERE id = %s;
        """, (req.attendance_status, (req.completion_remarks or "").strip() or None, e_id))
        updated = {"id": e_id, "attendance_status": req.attendance_status}

    return {"status": "success", "data": {"id": str(updated["id"]), "attendance_status": updated["attendance_status"]}}


@router.get("/my")
def get_my_training(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        year = get_active_academic_year(cur)
        policy = get_year_policy(cur, year["id"])
        rec = get_student_academic_record(cur, current_user["id"], year["id"])
        asum = get_student_assessment_summary(cur, current_user["id"], year["id"])
        needs = compute_auto_training_needs(rec, policy, asum, current_user.get("verified_skills"))

        cur.execute("""
            SELECT te.id AS enrollment_id, te.assignment_source, te.trigger_reason,
                   te.attendance_status, te.completion_remarks, te.updated_at,
                   ts.id AS session_id, ts.title, ts.category, ts.trainer_name,
                   ts.schedule_datetime, ts.venue, ts.description, ts.status AS session_status
            FROM training_enrollments te
            JOIN training_sessions ts ON ts.id = te.session_id
            WHERE te.user_id = %s AND ts.academic_year_id = %s
            ORDER BY ts.schedule_datetime IS NULL ASC, ts.schedule_datetime DESC;
        """, (current_user["id"], year["id"]))
        enrollments = cur.fetchall()

    return {
        "status": "success",
        "academic_year": year,
        "needs": needs,
        "enrollments": [
            {
                "enrollment_id": str(e["enrollment_id"]),
                "session_id": str(e["session_id"]),
                "title": e["title"],
                "category": e["category"],
                "trainer_name": e.get("trainer_name") or "",
                "schedule_datetime": e["schedule_datetime"].isoformat() if e.get("schedule_datetime") else None,
                "venue": e.get("venue") or "",
                "description": e.get("description") or "",
                "session_status": e["session_status"],
                "assignment_source": e["assignment_source"],
                "trigger_reason": e.get("trigger_reason") or "",
                "attendance_status": e["attendance_status"],
                "completion_remarks": e.get("completion_remarks") or "",
            }
            for e in enrollments
        ],
    }
