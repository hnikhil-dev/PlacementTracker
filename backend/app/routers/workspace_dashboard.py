from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.auth import require_admin
from app.database import get_db
from app.routers.alumni import GRADUATES, add_follow_up_state
from app.routers.calendar import backlog_data, calendar_date, calendar_rows
from app.routers.reports import annual_data, build_report

router = APIRouter(prefix="/api/admin", tags=["admin dashboard"])


@router.get("/dashboard")
def admin_dashboard(academic_year_id: UUID, response: Response, admin=Depends(require_admin)):
    response.headers["Cache-Control"] = "private, no-store"
    year_id = str(academic_year_id)
    year, students, offers, admissions = annual_data(year_id)
    outcome_rows = build_report("summary", year, students, offers, admissions)["tables"][0]["rows"]
    outcomes = dict(outcome_rows)
    current = [student for student in students if not student["is_graduated"]]
    today = calendar_date()
    end = today + timedelta(days=8)
    backlog = backlog_data(academic_year_id, today)
    pending = [task for task in backlog["tasks"] if not task["completed"]]

    with get_db() as cur:
        items = [event for event in calendar_rows(cur, year_id, today, end) if event["status"] != "Cancelled"]
        cur.execute("""
            SELECT COUNT(*) AS count
            FROM placement_records p
            JOIN users u ON u.id=p.user_id AND u.role='student'
            WHERE p.academic_year_id=%s AND p.status IN ('Offered','Accepted','Joined')
              AND NOT EXISTS (SELECT 1 FROM placement_proofs f WHERE f.placement_id=p.id)
        """, (year_id,))
        missing_proof = cur.fetchone()["count"]
        cur.execute(GRADUATES + " AND g.academic_year_id = %s", (year_id,))
        pending_alumni = sum(add_follow_up_state(row, today)["follow_up_due"] for row in cur.fetchall())

    now_events = [event for event in items if event["day"] == today.isoformat()]
    next_events = [event for event in items if event["day"] > today.isoformat()]
    return {
        "year": year,
        "date": today,
        "students": {
            "current": len(current),
            "final_year": sum(student["study_year"] == 4 for student in current),
            "selected": outcomes["Selected students"],
            "joined": outcomes["Joined students"],
            "higher_studies": outcomes["Higher studies"],
        },
        "today": {"count": len(now_events), "items": now_events[:4]},
        "upcoming": {"count": len(next_events), "items": next_events[:5]},
        "attention": {
            "pending_tasks": len(pending),
            "overdue_tasks": sum(bool(task["due_on"] and task["due_on"] < today) for task in pending),
            "attendance": sum(item["source"] in ("training", "visit") for item in backlog["reminders"]),
            "company": sum(item["source"] == "company" and item["due_on"] <= today
                           for item in backlog["reminders"]),
            "missing_proof": missing_proof,
            "alumni_followups": pending_alumni,
        },
    }
