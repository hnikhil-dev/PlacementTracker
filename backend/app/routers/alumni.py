from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from app.auth import require_admin, require_student
from app.database import get_db
from app.services.eligibility_service import log_audit


router = APIRouter(prefix="/api", tags=["alumni"])
PRIVATE = {"Cache-Control": "private, no-store"}
STATUS_REVIEW_DAYS = 180
RETRY_DAYS = 14


class ActivityUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    revision: int = Field(ge=0)
    activity: Literal["Employed", "Higher studies", "Self-employed", "Preparing for exams", "Seeking employment", "Other"]
    organization: str = Field("", max_length=255)
    role_or_course: str = Field("", max_length=255)
    location: str = Field("", max_length=255)
    started_on: date | None = None
    details: str = Field("", max_length=1000)


class FollowUp(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    revision: int = Field(ge=0)
    outcome: Literal["Reached", "No response", "Contact details outdated"]
    next_on: date | None = None
    notes: str = Field("", max_length=1000)


GRADUATES = """
    WITH graduation AS (
        SELECT s.user_id, s.academic_year_id, s.roll_number, s.branch_id,
               y.label AS graduation_year,
               ROW_NUMBER() OVER (
                   PARTITION BY s.user_id
                   ORDER BY COALESCE(YEAR(y.end_date),
                                     CASE WHEN y.label REGEXP '^[0-9]{4}' THEN CAST(LEFT(y.label, 4) AS UNSIGNED) + 1 END,
                                     YEAR(y.start_date), YEAR(y.created_at)) DESC,
                            y.end_date DESC, y.start_date DESC, y.label DESC, s.id
               ) AS graduation_rank
        FROM student_academic_records s
        JOIN academic_years y ON y.id = s.academic_year_id
        WHERE s.is_graduated = TRUE
    )
    SELECT g.user_id, g.academic_year_id, g.graduation_year, g.roll_number,
           u.full_name, u.email, u.is_active, b.code AS branch_code,
           a.activity, a.organization, a.role_or_course, a.recorded_at AS activity_updated_at,
           f.outcome AS contact_outcome, f.next_on, f.recorded_at AS last_contact_on
    FROM graduation g
    JOIN users u ON u.id = g.user_id AND u.role = 'student'
    LEFT JOIN branches b ON b.id = g.branch_id
    LEFT JOIN alumni_activity a ON a.user_id = g.user_id AND a.revision = (
        SELECT MAX(revision) FROM alumni_activity WHERE user_id = g.user_id
    )
    LEFT JOIN alumni_follow_ups f ON f.user_id = g.user_id AND f.revision = (
        SELECT MAX(revision) FROM alumni_follow_ups WHERE user_id = g.user_id
    )
    WHERE g.graduation_rank = 1
"""


def add_follow_up_state(row, today):
    updated, contacted = row["activity_updated_at"], row["last_contact_on"]
    if contacted and (updated is None or contacted > updated):
        due = row["next_on"]
    elif updated:
        due = updated.date() + timedelta(days=STATUS_REVIEW_DAYS)
    else:
        due = None
    row["follow_up_due_on"] = due
    row["follow_up_due"] = due is None or due <= today
    return row


def get_graduate(cur, user_id, required=True):
    cur.execute(GRADUATES + " AND g.user_id = %s", (user_id,))
    graduate = cur.fetchone()
    if not graduate and required:
        raise HTTPException(404, "No graduation record was found for this person.")
    return graduate


def detail(cur, graduate, staff):
    user_id = graduate["user_id"]
    cur.execute("""
        SELECT revision, activity, organization, role_or_course, location, started_on, details, recorded_by, recorded_at
        FROM alumni_activity WHERE user_id = %s ORDER BY revision DESC
    """, (user_id,))
    activities = list(cur.fetchall())
    cur.execute("""
        SELECT p.company_name, p.role_title, p.joined_on, y.label AS academic_year
        FROM placement_records p
        JOIN academic_years y ON y.id = p.academic_year_id
        WHERE p.user_id = %s AND p.status = 'Joined'
        ORDER BY p.joined_on DESC, y.label DESC, p.id
    """, (user_id,))
    placements = list(cur.fetchall())
    cur.execute("""
        SELECT h.institution, h.course, h.country, h.status, h.admission_year, y.label AS academic_year
        FROM higher_studies_records h
        JOIN academic_years y ON y.id = h.academic_year_id
        WHERE h.user_id = %s AND h.status IN ('Admitted', 'Enrolled')
        ORDER BY h.admission_year DESC, y.label DESC, h.id
    """, (user_id,))
    admissions = list(cur.fetchall())
    data = {
        "graduate": {key: graduate[key] for key in (
            "user_id", "graduation_year", "roll_number", "full_name", "branch_code"
        )},
        "activities": activities,
        "college_placements": placements,
        "college_admissions": admissions,
    }
    if staff:
        cur.execute("""
            SELECT revision, outcome, next_on, notes, recorded_at
            FROM alumni_follow_ups WHERE user_id = %s ORDER BY revision DESC
        """, (user_id,))
        data["graduate"] = add_follow_up_state(graduate, date.today())
        data["follow_ups"] = list(cur.fetchall())
    return data


@router.get("/admin/alumni")
def list_alumni(response: Response, current_user: dict = Depends(require_admin)):
    response.headers.update(PRIVATE)
    with get_db() as cur:
        cur.execute(GRADUATES + " ORDER BY u.full_name, u.id")
        today = date.today()
        return {"data": [add_follow_up_state(row, today) for row in cur.fetchall()]}


@router.get("/admin/alumni/{user_id}")
def get_alumnus(user_id: UUID, response: Response, current_user: dict = Depends(require_admin)):
    response.headers.update(PRIVATE)
    with get_db() as cur:
        return {"data": detail(cur, get_graduate(cur, str(user_id)), staff=True)}


@router.get("/alumni/me")
def my_alumni_profile(response: Response, current_user: dict = Depends(require_student)):
    response.headers.update(PRIVATE)
    with get_db() as cur:
        graduate = get_graduate(cur, current_user["id"], required=False)
        return {"is_alumni": bool(graduate), "data": detail(cur, graduate, staff=False) if graduate else None}


def lock_graduate(cur, user_id):
    # Serialize staff and alumni updates, including the first write with no prior activity.
    cur.execute("SELECT id FROM users WHERE id = %s AND role = 'student' FOR UPDATE", (user_id,))
    if not cur.fetchone():
        raise HTTPException(404, "No graduation record was found for this person.")
    return get_graduate(cur, user_id)


def save_activity(user_id, update, current_user, source):
    if update.started_on and update.started_on > date.today():
        raise HTTPException(422, "Enter a start date on or before today.")
    with get_db() as cur:
        graduate = lock_graduate(cur, user_id)
        cur.execute("""
            SELECT revision, activity FROM alumni_activity
            WHERE user_id = %s ORDER BY revision DESC LIMIT 1
        """, (user_id,))
        old = cur.fetchone()
        revision = old["revision"] if old else 0
        if update.revision != revision:
            raise HTTPException(409, "The activity has changed. Reload the latest details before saving.")
        cur.execute("""
            INSERT INTO alumni_activity
                (user_id, revision, activity, organization, role_or_course, location,
                 started_on, details, recorded_by, actor_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (user_id, revision + 1, update.activity, update.organization, update.role_or_course,
              update.location, update.started_on, update.details, source, current_user["id"]))
        log_audit(cur, graduate["academic_year_id"], "alumni", user_id, "ALUMNI_ACTIVITY_UPDATED", old,
                  {"activity": update.activity, "recorded_by": source}, current_user["id"])
    return {"revision": revision + 1}


@router.post("/alumni/me/activity")
def update_my_activity(update: ActivityUpdate, current_user: dict = Depends(require_student)):
    return save_activity(current_user["id"], update, current_user, "Alumnus")


@router.post("/admin/alumni/{user_id}/activity")
def update_alumni_activity(user_id: UUID, update: ActivityUpdate, current_user: dict = Depends(require_admin)):
    return save_activity(str(user_id), update, current_user, "Staff")


@router.post("/admin/alumni/{user_id}/follow-up")
def record_follow_up(user_id: UUID, update: FollowUp, current_user: dict = Depends(require_admin)):
    today = date.today()
    if update.next_on and update.next_on < today:
        raise HTTPException(422, "Choose today or a later date for the next follow-up.")
    user_id = str(user_id)
    with get_db() as cur:
        graduate = lock_graduate(cur, user_id)
        cur.execute("""
            SELECT revision FROM alumni_follow_ups
            WHERE user_id = %s ORDER BY revision DESC LIMIT 1
        """, (user_id,))
        previous = cur.fetchone()
        revision = previous["revision"] if previous else 0
        if update.revision != revision:
            raise HTTPException(409, "The follow-up has changed. Reload the latest details before saving.")
        days = STATUS_REVIEW_DAYS if update.outcome == "Reached" and graduate["activity"] else RETRY_DAYS
        next_on = update.next_on or today + timedelta(days=days)
        cur.execute("""
            INSERT INTO alumni_follow_ups (user_id, revision, outcome, next_on, notes, actor_id)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (user_id, revision + 1, update.outcome, next_on, update.notes, current_user["id"]))
        log_audit(cur, graduate["academic_year_id"], "alumni", user_id, "ALUMNI_FOLLOW_UP_RECORDED", None,
                  {"outcome": update.outcome, "next_on": next_on}, current_user["id"])
    return {"revision": revision + 1, "next_on": next_on}
