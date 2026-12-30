import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_int_list, to_json, parse_iso_dt_utc_naive
from app.auth import get_current_user, require_admin, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    resolve_academic_year,
    get_student_academic_record,
)

logger = logging.getLogger("placement-tracker.routers.visits")
router = APIRouter(prefix="/api/visits", tags=["industrial-visits"])


class VisitRequest(BaseModel):
    academic_year_id: str | None = None
    company_name: str
    company_id: str | None = None
    industry_domain: str | None = None
    visit_date: str
    rsvp_deadline: str | None = None
    venue: str
    coordinator_name: str | None = None
    target_branches: list[str] = []
    target_study_years: list[int] = []
    max_capacity: int | None = None
    itinerary: str | None = None
    post_visit_report: str | None = None
    status: str = "Scheduled"


class AttendanceEntry(BaseModel):
    user_id: str
    attendance_status: str  # "Pending", "Present", "Absent"
    feedback: str | None = None


class BulkAssignVisitRequest(BaseModel):
    user_ids: list[str]


@router.get("")
def list_visits(
    academic_year_id: str | None = Query(None),
    current_user: dict = Depends(get_current_user),
):
    is_staff = current_user.get("role") in ("admin", "exam_section")
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id if is_staff else None)
        cur.execute("""
            SELECT iv.*,
                   COUNT(CASE WHEN vr.rsvp_status = 'Registered' THEN 1 END) AS registered_count
            FROM industrial_visits iv
            LEFT JOIN visit_registrations vr ON vr.visit_id = iv.id
            WHERE iv.academic_year_id = %s
            GROUP BY iv.id
            ORDER BY iv.visit_date DESC;
        """, (year["id"],))
        visits = cur.fetchall()

        my_regs = {}
        if current_user.get("role") == "student":
            cur.execute("""
                SELECT visit_id, rsvp_status, attendance_status, feedback
                FROM visit_registrations
                WHERE user_id = %s;
            """, (current_user["id"],))
            for r in cur.fetchall():
                my_regs[str(r["visit_id"])] = {
                    "rsvp_status": r["rsvp_status"],
                    "attendance_status": r["attendance_status"],
                    "feedback": r.get("feedback") or "",
                }

    return {
        "status": "success",
        "academic_year": year,
        "data": [
            {
                "id": str(v["id"]),
                "academic_year_id": str(v["academic_year_id"]),
                "company_name": v["company_name"],
                "company_id": str(v["company_id"]) if v.get("company_id") else None,
                "industry_domain": v.get("industry_domain") or "",
                "visit_date": v["visit_date"].isoformat() if v.get("visit_date") else None,
                "rsvp_deadline": v["rsvp_deadline"].isoformat() if v.get("rsvp_deadline") else None,
                "venue": v["venue"],
                "coordinator_name": v.get("coordinator_name") or "",
                "target_branches": parse_skills(v.get("target_branches")),
                "target_study_years": parse_int_list(v.get("target_study_years")),
                "max_capacity": v.get("max_capacity"),
                "registered_count": int(v["registered_count"] or 0),
                "itinerary": v.get("itinerary") or "",
                "post_visit_report": v.get("post_visit_report") or "",
                "status": v["status"],
                "my_registration": my_regs.get(str(v["id"])),
            }
            for v in visits
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_visit(req: VisitRequest, current_user: dict = Depends(require_admin)):
    if req.status not in ("Scheduled", "Completed", "Cancelled"):
        raise HTTPException(status_code=400, detail="Invalid visit status.")

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        comp_id = None
        comp_name = req.company_name.strip()
        if req.company_id:
            c_uuid = str(uuid.UUID(req.company_id))
            cur.execute("SELECT id, name FROM companies WHERE id = %s;", (c_uuid,))
            c = cur.fetchone()
            if c:
                comp_id = str(c["id"])
                comp_name = c["name"]

        new_id = str(uuid.uuid4())
        cur.execute("""
            INSERT INTO industrial_visits (
                id, academic_year_id, company_name, company_id, industry_domain,
                visit_date, rsvp_deadline, venue, coordinator_name,
                target_branches, target_study_years, max_capacity,
                itinerary, post_visit_report, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """, (
            new_id, year["id"], comp_name, comp_id, (req.industry_domain or "").strip() or None,
            parse_iso_dt_utc_naive(req.visit_date), parse_iso_dt_utc_naive(req.rsvp_deadline), req.venue.strip(),
            (req.coordinator_name or "").strip() or None,
            to_json([b.strip().upper() for b in req.target_branches if b.strip()]),
            to_json(req.target_study_years), req.max_capacity,
            (req.itinerary or "").strip() or None,
            (req.post_visit_report or "").strip() or None,
            req.status,
        ))

    return {"status": "success", "id": new_id, "message": "Industrial visit scheduled."}


@router.put("/{visit_id}")
def update_visit(visit_id: str, req: VisitRequest, current_user: dict = Depends(require_admin)):
    if req.status not in ("Scheduled", "Completed", "Cancelled"):
        raise HTTPException(status_code=400, detail="Invalid visit status.")
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    with get_db() as cur:
        cur.execute("SELECT id FROM industrial_visits WHERE id = %s;", (v_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Industrial visit not found.")

        comp_id = req.company_id
        comp_name = req.company_name.strip()
        if comp_id:
            cur.execute("SELECT name FROM companies WHERE id = %s;", (comp_id,))
            c = cur.fetchone()
            if c:
                comp_name = c["name"]

        cur.execute("""
            UPDATE industrial_visits
            SET company_name = %s, company_id = %s, industry_domain = %s,
                visit_date = %s, rsvp_deadline = %s, venue = %s, coordinator_name = %s,
                target_branches = %s, target_study_years = %s, max_capacity = %s,
                itinerary = %s, post_visit_report = %s, status = %s
            WHERE id = %s;
        """, (
            comp_name, comp_id, (req.industry_domain or "").strip() or None,
            parse_iso_dt_utc_naive(req.visit_date), parse_iso_dt_utc_naive(req.rsvp_deadline), req.venue.strip(),
            (req.coordinator_name or "").strip() or None,
            to_json([b.strip().upper() for b in req.target_branches if b.strip()]),
            to_json(req.target_study_years), req.max_capacity,
            (req.itinerary or "").strip() or None,
            (req.post_visit_report or "").strip() or None,
            req.status, v_id,
        ))

    return {"status": "success", "message": "Industrial visit updated."}


@router.post("/{visit_id}/rsvp")
def rsvp_visit(visit_id: str, current_user: dict = Depends(require_student)):
    """Locks industrial_visits row FOR UPDATE to prevent capacity overbooking (Loophole 2.10)."""
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    now = datetime.datetime.now(datetime.timezone.utc)
    with get_db() as cur:
        cur.execute("SELECT * FROM industrial_visits WHERE id = %s FOR UPDATE;", (v_id,))
        visit = cur.fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="Industrial visit not found.")
        if visit["status"] != "Scheduled":
            raise HTTPException(status_code=400, detail="This visit is not open for registration.")

        active_year = get_active_academic_year(cur)
        if str(visit["academic_year_id"]) != active_year["id"]:
            raise HTTPException(status_code=400, detail="Visit does not belong to the active academic year.")

        deadline = visit.get("rsvp_deadline")
        if deadline:
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=datetime.timezone.utc)
            if now > deadline:
                raise HTTPException(status_code=400, detail="RSVP deadline for this industrial visit has passed.")

        # Branch / study year check
        rec = get_student_academic_record(cur, current_user["id"], active_year["id"])
        t_branches = [b.upper() for b in parse_skills(visit.get("target_branches"))]
        if t_branches and (not rec or (rec.get("branch_code") or "").upper() not in t_branches):
            raise HTTPException(status_code=400, detail="This industrial visit is restricted to specific branches.")
        t_years = parse_int_list(visit.get("target_study_years"))
        if t_years and (not rec or int(rec.get("study_year") or 0) not in t_years):
            raise HTTPException(status_code=400, detail="This industrial visit is restricted to specific study years.")

        # Check existing registration
        cur.execute("""
            SELECT id, rsvp_status FROM visit_registrations
            WHERE visit_id = %s AND user_id = %s;
        """, (v_id, current_user["id"]))
        existing = cur.fetchone()
        if existing and existing["rsvp_status"] == "Registered":
            return {"status": "success", "message": "Already registered for this visit."}

        # Capacity check under row lock
        max_cap = visit.get("max_capacity")
        if max_cap is not None:
            cur.execute("""
                SELECT COUNT(*) AS cnt FROM visit_registrations
                WHERE visit_id = %s AND rsvp_status = 'Registered';
            """, (v_id,))
            reg_cnt = int(cur.fetchone()["cnt"] or 0)
            if reg_cnt >= int(max_cap):
                raise HTTPException(status_code=400, detail="Industrial visit capacity is full.")

        cur.execute("""
            INSERT INTO visit_registrations (id, visit_id, user_id, rsvp_status)
            VALUES (%s, %s, %s, 'Registered')
            ON DUPLICATE KEY UPDATE
                rsvp_status = 'Registered',
                registered_at = NOW();
        """, (str(uuid.uuid4()), v_id, current_user["id"]))

    return {"status": "success", "message": "RSVP confirmed for industrial visit."}


@router.delete("/{visit_id}/rsvp")
def cancel_visit_rsvp(visit_id: str, current_user: dict = Depends(require_student)):
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    now = datetime.datetime.now(datetime.timezone.utc)
    with get_db() as cur:
        cur.execute("SELECT rsvp_deadline, status FROM industrial_visits WHERE id = %s FOR UPDATE;", (v_id,))
        visit = cur.fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="Visit not found.")
        deadline = visit.get("rsvp_deadline")
        if deadline:
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=datetime.timezone.utc)
            if now > deadline:
                raise HTTPException(status_code=400, detail="RSVP cancellation deadline has passed.")

        cur.execute("SELECT id FROM visit_registrations WHERE visit_id = %s AND user_id = %s;", (v_id, current_user["id"]))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Registration not found.")

        cur.execute("""
            UPDATE visit_registrations
            SET rsvp_status = 'Cancelled'
            WHERE visit_id = %s AND user_id = %s;
        """, (v_id, current_user["id"]))

    return {"status": "success", "message": "Visit RSVP cancelled."}


@router.get("/{visit_id}/registrations")
def get_visit_registrations(visit_id: str, current_user: dict = Depends(require_admin)):
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    with get_db() as cur:
        cur.execute("""
            SELECT vr.*, u.full_name, u.email, b.code AS branch_code, sar.study_year
            FROM visit_registrations vr
            JOIN industrial_visits iv ON iv.id = vr.visit_id
            JOIN users u ON u.id = vr.user_id
            LEFT JOIN student_academic_records sar
                ON sar.user_id = vr.user_id AND sar.academic_year_id = iv.academic_year_id
            LEFT JOIN branches b ON b.id = sar.branch_id
            WHERE vr.visit_id = %s
            ORDER BY u.full_name ASC;
        """, (v_id,))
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
                "rsvp_status": r["rsvp_status"],
                "attendance_status": r["attendance_status"],
                "feedback": r.get("feedback") or "",
                "registered_at": r["registered_at"].isoformat() if r.get("registered_at") else None,
            }
            for r in rows
        ],
    }


@router.put("/{visit_id}/attendance")
def mark_visit_attendance(
    visit_id: str,
    entries: list[AttendanceEntry],
    current_user: dict = Depends(require_admin),
):
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    with get_db() as cur:
        for e in entries:
            if e.attendance_status not in ("Pending", "Present", "Absent"):
                raise HTTPException(status_code=400, detail="Invalid attendance_status.")
            cur.execute("""
                UPDATE visit_registrations
                SET attendance_status = %s, feedback = COALESCE(%s, feedback)
                WHERE visit_id = %s AND user_id = %s;
            """, (e.attendance_status, e.feedback, v_id, e.user_id))

    return {"status": "success", "message": f"Updated attendance for {len(entries)} student(s)."}


@router.post("/{visit_id}/assign-bulk")
def bulk_assign_visit(
    visit_id: str,
    req: BulkAssignVisitRequest,
    current_user: dict = Depends(require_admin),
):
    try:
        v_id = str(uuid.UUID(visit_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid visit_id.")

    assigned = 0
    with get_db() as cur:
        cur.execute("SELECT max_capacity FROM industrial_visits WHERE id = %s FOR UPDATE;", (v_id,))
        visit = cur.fetchone()
        if not visit:
            raise HTTPException(status_code=404, detail="Visit not found.")

        max_cap = visit.get("max_capacity")
        cur.execute("""
            SELECT COUNT(*) AS cnt FROM visit_registrations
            WHERE visit_id = %s AND rsvp_status = 'Registered';
        """, (v_id,))
        current_cnt = int(cur.fetchone()["cnt"] or 0)

        for uid in req.user_ids:
            if max_cap is not None and current_cnt >= int(max_cap):
                break
            try:
                u_uuid = str(uuid.UUID(uid))
            except ValueError:
                continue
            cur.execute("""
                INSERT IGNORE INTO visit_registrations (id, visit_id, user_id, rsvp_status)
                VALUES (%s, %s, %s, 'Registered');
            """, (str(uuid.uuid4()), v_id, u_uuid))
            if cur.rowcount > 0:
                assigned += 1
                current_cnt += 1

    return {"status": "success", "assigned_count": assigned}
