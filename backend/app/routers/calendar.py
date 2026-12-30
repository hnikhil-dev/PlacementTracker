from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from app.auth import require_admin, require_student
from app.database import get_db, in_placeholders, parse_int_list, parse_skills, to_json
from app.services.eligibility_service import (
    get_student_academic_record, log_audit, resolve_academic_year,
)


router = APIRouter(prefix="/api", tags=["calendar"])
CAMPUS_ZONE = timezone(timedelta(hours=5, minutes=30), "IST")
EVENT_CATEGORIES = Literal[
    "Recruitment drive", "Mock interview", "Aptitude test", "Training", "Industrial visit",
    "Guest lecture", "Workshop", "Company meeting", "Other",
]


class CalendarItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: UUID | None = None
    academic_year_id: UUID
    title: str = Field(min_length=1, max_length=200)
    staff_id: UUID | None = None
    description: str = Field("", max_length=1500)
    revision: int = Field(0, ge=0)


class CalendarEvent(CalendarItem):
    category: EVENT_CATEGORIES
    day: date
    at: time | None = None
    venue: str = Field("", max_length=200)
    audience: Literal["Staff", "Students"] = "Staff"
    branch_ids: list[UUID] = Field(default_factory=list, max_length=100)
    study_years: list[Literal[1, 2, 3, 4]] = Field(default_factory=list, max_length=4)
    cancelled: bool = False


class ActivityTask(CalendarItem):
    due_on: date | None = None
    completed: bool = False


def calendar_date():
    return datetime.now(CAMPUS_ZONE).date()


def include_for_student(branches, years, record):
    branch_tokens = {branch.casefold() for branch in parse_skills(branches)}
    year_numbers = parse_int_list(years)
    student_branch = {(record.get(key) or "").casefold() for key in ("branch_code", "branch_name")}
    return (not branch_tokens or bool(branch_tokens & student_branch)) and (
        not year_numbers or record.get("study_year") in year_numbers
    )


def event_day(value):
    return value.date() if isinstance(value, datetime) else value


def calendar_rows(cur, year, start, end, student_id=None, record=None):
    items = []

    def add(row, kind, source, starts, all_day=False):
        if not starts or not start <= event_day(starts) < end:
            return
        items.append({
            "id": row["id"], "kind": kind, "source": source, "title": row["title"],
            "day": event_day(starts).isoformat(), "time": None if all_day else starts.strftime("%H:%M"),
            "venue": row.get("venue") or "", "status": row.get("status") or "",
            "description": row.get("description") or "",
        })

    cur.execute("""
        SELECT e.*, u.full_name AS staff_name
        FROM calendar_events e LEFT JOIN users u ON u.id=e.staff_id
        WHERE e.academic_year_id=%s AND e.starts_at >= %s AND e.starts_at < %s
    """, (year, start, end))
    for row in cur.fetchall():
        branches, years = parse_skills(row["branch_ids"]), parse_int_list(row["study_years"])
        if student_id and (row["audience"] != "Students" or row["cancelled"]
                           or (branches and record.get("branch_id") not in branches)
                           or (years and record.get("study_year") not in years)):
            continue
        if row["cancelled"]:
            row["status"] = "Cancelled"
        add(row, row["category"], "custom", row["starts_at"], row["all_day"])
        if not student_id:
            items[-1].update(audience=row["audience"], branch_ids=branches, study_years=years,
                             staff_id=row["staff_id"], staff_name=row["staff_name"],
                             cancelled=bool(row["cancelled"]), revision=row["revision"])

    training_sql = """
        SELECT t.id, t.title, t.schedule_datetime, t.venue, t.status
        FROM training_sessions t
        WHERE t.academic_year_id=%s AND t.schedule_datetime >= %s AND t.schedule_datetime < %s
    """
    args = (year, start, end)
    if student_id:
        training_sql += """ AND t.status <> 'Cancelled' AND EXISTS (
            SELECT 1 FROM training_enrollments e WHERE e.session_id=t.id AND e.user_id=%s
        )"""
        args = (*args, student_id)
    cur.execute(training_sql, args)
    for row in cur.fetchall():
        add(row, "Training", "training", row["schedule_datetime"])

    visit_sql = """
        SELECT v.id, v.company_name AS title, v.visit_date, v.rsvp_deadline, v.venue,
               v.status, v.target_branches, v.target_study_years
        FROM industrial_visits v
        WHERE v.academic_year_id=%s AND (
            (v.visit_date >= %s AND v.visit_date < %s) OR (v.rsvp_deadline >= %s AND v.rsvp_deadline < %s))
    """
    cur.execute(visit_sql, (year, start, end, start, end))
    for row in cur.fetchall():
        if student_id and (row["status"] == "Cancelled" or
                           not include_for_student(row["target_branches"], row["target_study_years"], record)):
            continue
        add(row, "Industrial visit", "visit", row["visit_date"])
        if row["status"] == "Scheduled" and row["rsvp_deadline"] and row["rsvp_deadline"] <= row["visit_date"]:
            add(row, "Visit registration deadline", "visit-deadline", row["rsvp_deadline"])

    cur.execute("""
        SELECT id, CONCAT(company_name, ' - ', role_title) AS title, deadline, allowed_branches, allowed_study_years,
               allow_dse, allowed_batch_years
        FROM internships
        WHERE academic_year_id=%s AND is_active=TRUE AND deadline >= %s AND deadline < %s
    """, (year, start, end))
    for row in cur.fetchall():
        if student_id:
            if not include_for_student(row["allowed_branches"], row["allowed_study_years"], record):
                continue
            batches = parse_int_list(row["allowed_batch_years"])
            if (record.get("is_dse") and not row["allow_dse"]) or (batches and record.get("batch_year") not in batches):
                continue
        add(row, "Application deadline", "drive", row["deadline"], all_day=True)
    return sorted(items, key=lambda item: (item["day"], item["time"] or "", item["title"].casefold(), item["id"]))


def read_calendar(response, start, end, academic_year_id=None, student_id=None):
    if not 1 <= (end - start).days <= 100:
        raise HTTPException(422, "Choose a date range of 1 to 100 days.")
    response.headers["Cache-Control"] = "private, no-store"
    with get_db() as cur:
        year = resolve_academic_year(cur, str(academic_year_id) if academic_year_id else None)
        record = get_student_academic_record(cur, student_id, year["id"]) if student_id else None
        if student_id and (not record or record["is_graduated"]):
            return {"items": [], "year": year["label"]}
        return {"items": calendar_rows(cur, year["id"], start, end, student_id, record), "year": year["label"]}


@router.get("/calendar/me")
def student_calendar(start: date, end: date, response: Response, student=Depends(require_student)):
    return read_calendar(response, start, end, student_id=student["id"])


@router.get("/admin/calendar")
def staff_calendar(academic_year_id: UUID, start: date, end: date, response: Response, admin=Depends(require_admin)):
    return read_calendar(response, start, end, academic_year_id)


@router.get("/admin/calendar/staff")
def staff_choices(admin=Depends(require_admin)):
    with get_db() as cur:
        cur.execute("SELECT id, full_name FROM users WHERE role='admin' AND is_active=TRUE ORDER BY full_name, id")
        return {"data": cur.fetchall()}


def event_values(cur, event):
    branches = list(dict.fromkeys(str(branch) for branch in event.branch_ids))
    if event.at and event.at.tzinfo:
        raise HTTPException(422, "Enter the event time in campus local time.")
    if event.audience == "Staff":
        branches, years = [], []
    else:
        years = sorted(set(event.study_years))
        if branches:
            cur.execute(f"SELECT id FROM branches WHERE id IN ({in_placeholders(branches)})", tuple(branches))
            if len(cur.fetchall()) != len(branches):
                raise HTTPException(422, "Choose a branch from the list.")
    return {
        "category": event.category, "starts_at": datetime.combine(event.day, event.at or time.min),
        "all_day": event.at is None, "venue": event.venue, "audience": event.audience,
        "branch_ids": to_json(branches), "study_years": to_json(years), "cancelled": event.cancelled,
    }


def save_item(item, admin, *, event):
    table = "calendar_events" if event else "activity_tasks"
    year = str(item.academic_year_id)
    item_id = str(item.id or uuid4())
    staff_id = str(item.staff_id) if item.staff_id else None
    with get_db() as cur:
        resolve_academic_year(cur, year)
        previous = None
        if item.id:
            cur.execute(f"SELECT * FROM {table} WHERE id=%s AND academic_year_id=%s FOR UPDATE", (item_id, year))
            previous = cur.fetchone()
            if not previous:
                raise HTTPException(404, "This item is no longer in the selected academic year.")
            if previous["revision"] != item.revision:
                raise HTTPException(409, "Someone updated this item. Reload the list before editing.")
        if staff_id and (not previous or previous["staff_id"] != staff_id):
            cur.execute("SELECT id FROM users WHERE id=%s AND role='admin' AND is_active=TRUE", (staff_id,))
            if not cur.fetchone():
                raise HTTPException(422, "Choose an active placement staff member.")
        values = {"title": item.title, "description": item.description, "staff_id": staff_id}
        values.update(event_values(cur, item) if event else {"due_on": item.due_on, "completed": item.completed})
        assignments = ", ".join(f"{key}=%s" for key in values)
        if previous:
            cur.execute(f"UPDATE {table} SET {assignments}, revision=revision+1 WHERE id=%s",
                        (*values.values(), item_id))
        else:
            cur.execute(f"INSERT INTO {table} SET id=%s, academic_year_id=%s, {assignments}",
                        (item_id, year, *values.values()))
        log_audit(cur, year, "calendar" if event else "activity", item_id,
                  "CALENDAR_EVENT_SAVED" if event else "ACTIVITY_TASK_SAVED", previous, values, admin["id"])
    return {"id": item_id}


@router.post("/admin/calendar/events")
def save_event(event: CalendarEvent, admin=Depends(require_admin)):
    return save_item(event, admin, event=True)


@router.post("/admin/activity-backlog/tasks")
def save_task(task: ActivityTask, admin=Depends(require_admin)):
    return save_item(task, admin, event=False)


def backlog_data(academic_year_id: UUID, today: date):
    with get_db() as cur:
        year = resolve_academic_year(cur, str(academic_year_id))
        cur.execute("""
            SELECT t.*, u.full_name AS staff_name FROM activity_tasks t
            LEFT JOIN users u ON t.staff_id=u.id
            WHERE t.academic_year_id=%s
            ORDER BY t.completed, t.due_on IS NULL, t.due_on, t.title, t.id
        """, (year["id"],))
        tasks = list(cur.fetchall())
        cur.execute("""
            SELECT t.id, t.title, DATE(t.schedule_datetime) AS due_on, 'training' AS source, COUNT(*) AS outstanding
            FROM training_sessions t JOIN training_enrollments e ON e.session_id=t.id
            WHERE t.academic_year_id=%s AND t.status <> 'Cancelled' AND t.schedule_datetime < %s
              AND e.attendance_status = 'Enrolled'
            GROUP BY t.id, t.title, t.schedule_datetime
            UNION ALL
            SELECT v.id, v.company_name, DATE(v.visit_date), 'visit', COUNT(*)
            FROM industrial_visits v JOIN visit_registrations r ON r.visit_id=v.id
            WHERE v.academic_year_id=%s AND v.status <> 'Cancelled' AND v.visit_date < %s
              AND r.rsvp_status='Registered' AND r.attendance_status='Pending'
            GROUP BY v.id, v.company_name, v.visit_date
            ORDER BY due_on, title
        """, (year["id"], today, year["id"], today))
        reminders = list(cur.fetchall())
        cur.execute("""
            WITH latest AS (
                SELECT company_id, next_followup_date, subject,
                    ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY contacted_at DESC, created_at DESC, id DESC) AS position
                FROM company_communications WHERE academic_year_id=%s
            )
            SELECT c.id, c.name AS title, latest.next_followup_date AS due_on, 'company' AS source, latest.subject
            FROM latest JOIN companies c ON c.id=latest.company_id
            WHERE latest.position=1 AND latest.next_followup_date IS NOT NULL
            ORDER BY due_on, title
        """, (year["id"],))
        reminders.extend(cur.fetchall())
    return {"tasks": tasks, "reminders": reminders, "today": today, "year": year["label"]}


@router.get("/admin/activity-backlog")
def activity_backlog(academic_year_id: UUID, response: Response, admin=Depends(require_admin)):
    response.headers["Cache-Control"] = "private, no-store"
    return backlog_data(academic_year_id, calendar_date())
