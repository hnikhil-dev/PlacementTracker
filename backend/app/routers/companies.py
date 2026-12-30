import csv
import io
import uuid
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from app.database import get_db, parse_iso_dt_utc_naive
from app.auth import require_admin
from app.services.eligibility_service import resolve_academic_year

logger = logging.getLogger("placement-tracker.routers.companies")
router = APIRouter(
    prefix="/api/companies",
    tags=["companies"],
    dependencies=[Depends(require_admin)],
)

VALID_REL_STATUS = ("Prospect", "Outreach", "Active", "MoU Signed", "On Hold")
VALID_CHANNELS = ("Email", "Phone Call", "Meeting", "Campus Visit", "MoU / Document")


class CompanyRequest(BaseModel):
    name: str
    industry: str | None = None
    website: str | None = None
    location: str | None = None
    hr_name: str | None = None
    hr_email: str | None = None
    hr_phone: str | None = None
    relationship_status: str = "Active"
    notes: str | None = None


class CommunicationRequest(BaseModel):
    academic_year_id: str | None = None
    internship_id: str | None = None
    contacted_at: str | None = None
    channel: str
    contact_person: str | None = None
    subject: str
    summary: str
    outcome: str | None = None
    next_followup_date: str | None = None
    attachment_url: str | None = None


@router.get("")
def list_companies():
    with get_db() as cur:
        cur.execute("""
            SELECT c.*,
                   (SELECT COUNT(*) FROM internships i WHERE i.company_id = c.id) AS drives_count,
                   (SELECT COUNT(*) FROM company_communications cc WHERE cc.company_id = c.id) AS comms_count,
                   (SELECT MAX(cc.contacted_at) FROM company_communications cc WHERE cc.company_id = c.id) AS last_contacted_at
            FROM companies c
            ORDER BY c.name ASC;
        """)
        rows = cur.fetchall()

    return {
        "status": "success",
        "data": [
            {
                "id": str(r["id"]),
                "name": r["name"],
                "industry": r.get("industry") or "",
                "website": r.get("website") or "",
                "location": r.get("location") or "",
                "hr_name": r.get("hr_name") or "",
                "hr_email": r.get("hr_email") or "",
                "hr_phone": r.get("hr_phone") or "",
                "relationship_status": r["relationship_status"],
                "notes": r.get("notes") or "",
                "drives_count": int(r["drives_count"] or 0),
                "comms_count": int(r["comms_count"] or 0),
                "last_contacted_at": r["last_contacted_at"].isoformat() if r.get("last_contacted_at") else None,
            }
            for r in rows
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_company(req: CompanyRequest):
    if req.relationship_status not in VALID_REL_STATUS:
        raise HTTPException(status_code=400, detail=f"relationship_status must be one of: {', '.join(VALID_REL_STATUS)}")
    name_clean = (req.name or "").strip()
    if not name_clean:
        raise HTTPException(status_code=400, detail="Company name is required.")

    new_id = str(uuid.uuid4())
    with get_db() as cur:
        cur.execute("SELECT id FROM companies WHERE LOWER(name) = LOWER(%s);", (name_clean,))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="Company with this name already exists.")

        cur.execute("""
            INSERT INTO companies (
                id, name, industry, website, location,
                hr_name, hr_email, hr_phone, relationship_status, notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
        """, (
            new_id, name_clean, (req.industry or "").strip() or None,
            (req.website or "").strip() or None, (req.location or "").strip() or None,
            (req.hr_name or "").strip() or None, (req.hr_email or "").strip() or None,
            (req.hr_phone or "").strip() or None, req.relationship_status,
            (req.notes or "").strip() or None,
        ))
        saved = {"id": new_id, "name": name_clean}

    return {"status": "success", "data": {"id": str(saved["id"]), "name": saved["name"]}}


@router.put("/{company_id}")
def update_company(company_id: str, req: CompanyRequest):
    if req.relationship_status not in VALID_REL_STATUS:
        raise HTTPException(status_code=400, detail="Invalid relationship_status.")
    try:
        c_id = str(uuid.UUID(company_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid company_id.")

    with get_db() as cur:
        cur.execute("SELECT id FROM companies WHERE id = %s;", (c_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Company not found.")
        cur.execute("""
            UPDATE companies
            SET name = %s, industry = %s, website = %s, location = %s,
                hr_name = %s, hr_email = %s, hr_phone = %s,
                relationship_status = %s, notes = %s
            WHERE id = %s;
        """, (
            req.name.strip(), (req.industry or "").strip() or None,
            (req.website or "").strip() or None, (req.location or "").strip() or None,
            (req.hr_name or "").strip() or None, (req.hr_email or "").strip() or None,
            (req.hr_phone or "").strip() or None, req.relationship_status,
            (req.notes or "").strip() or None, c_id,
        ))
        cur.execute("UPDATE industrial_visits SET company_name = %s WHERE company_id = %s;", (req.name.strip(), c_id))
        cur.execute("UPDATE internships SET company_name = %s WHERE company_id = %s;", (req.name.strip(), c_id))
        updated = {"id": c_id, "name": req.name.strip()}

    return {"status": "success", "data": {"id": str(updated["id"]), "name": updated["name"]}}


@router.get("/{company_id}/communications")
def list_company_communications(
    company_id: str,
    academic_year_id: str | None = Query(None),
    all_years: bool = Query(False),
):
    try:
        c_id = str(uuid.UUID(company_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid company_id.")

    with get_db() as cur:
        where = ["cc.company_id = %s"]
        params: list = [c_id]
        if not all_years:
            year = resolve_academic_year(cur, academic_year_id)
            where.append("cc.academic_year_id = %s")
            params.append(year["id"])

        cur.execute(f"""
            SELECT cc.*, ay.label AS academic_year_label,
                   u.full_name AS logged_by_name,
                   i.role_title AS internship_role
            FROM company_communications cc
            JOIN academic_years ay ON ay.id = cc.academic_year_id
            LEFT JOIN users u ON u.id = cc.logged_by
            LEFT JOIN internships i ON i.id = cc.internship_id
            WHERE {' AND '.join(where)}
            ORDER BY cc.contacted_at DESC;
        """, tuple(params))
        rows = cur.fetchall()

    return {
        "status": "success",
        "data": [
            {
                "id": str(r["id"]),
                "company_id": str(r["company_id"]),
                "academic_year_id": str(r["academic_year_id"]),
                "academic_year_label": r["academic_year_label"],
                "internship_id": str(r["internship_id"]) if r.get("internship_id") else None,
                "internship_role": r.get("internship_role") or "",
                "contacted_at": r["contacted_at"].isoformat() if r.get("contacted_at") else None,
                "channel": r["channel"],
                "contact_person": r.get("contact_person") or "",
                "subject": r["subject"],
                "summary": r["summary"],
                "outcome": r.get("outcome") or "",
                "next_followup_date": r["next_followup_date"].isoformat() if r.get("next_followup_date") else None,
                "attachment_url": r.get("attachment_url") or "",
                "logged_by_name": r.get("logged_by_name") or "",
            }
            for r in rows
        ],
    }


@router.post("/{company_id}/communications", status_code=status.HTTP_201_CREATED)
def log_company_communication(
    company_id: str,
    req: CommunicationRequest,
    current_user: dict = Depends(require_admin),
):
    if req.channel not in VALID_CHANNELS:
        raise HTTPException(status_code=400, detail=f"channel must be one of: {', '.join(VALID_CHANNELS)}")
    try:
        c_id = str(uuid.UUID(company_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid company_id.")

    with get_db() as cur:
        cur.execute("SELECT id FROM companies WHERE id = %s;", (c_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Company not found.")

        year = resolve_academic_year(cur, req.academic_year_id)
        new_id = str(uuid.uuid4())
        cur.execute("""
            INSERT INTO company_communications (
                id, company_id, academic_year_id, internship_id, contacted_at,
                channel, contact_person, subject, summary, outcome,
                next_followup_date, attachment_url, logged_by
            )
            VALUES (%s, %s, %s, %s, COALESCE(%s, NOW()), %s, %s, %s, %s, %s, %s, %s, %s);
        """, (
            new_id, c_id, year["id"], req.internship_id or None, parse_iso_dt_utc_naive(req.contacted_at),
            req.channel, (req.contact_person or "").strip() or None,
            req.subject.strip(), req.summary.strip(),
            (req.outcome or "").strip() or None, req.next_followup_date or None,
            (req.attachment_url or "").strip() or None, str(current_user["id"]),
        ))

    return {"status": "success", "id": new_id, "message": "Communication logged."}


@router.get("/communications/export")
def export_communications_csv(
    academic_year_id: str | None = Query(None),
    company_id: str | None = Query(None),
    all_years: bool = Query(False),
):
    with get_db() as cur:
        where = ["1=1"]
        params: list = []
        if company_id:
            where.append("cc.company_id = %s")
            params.append(company_id)
        if not all_years:
            year = resolve_academic_year(cur, academic_year_id)
            where.append("cc.academic_year_id = %s")
            params.append(year["id"])

        cur.execute(f"""
            SELECT c.name AS company_name, ay.label AS year_label, cc.contacted_at,
                   cc.channel, cc.contact_person, cc.subject, cc.summary,
                   cc.outcome, cc.next_followup_date, u.full_name AS logged_by_name
            FROM company_communications cc
            JOIN companies c ON c.id = cc.company_id
            JOIN academic_years ay ON ay.id = cc.academic_year_id
            LEFT JOIN users u ON u.id = cc.logged_by
            WHERE {' AND '.join(where)}
            ORDER BY cc.contacted_at DESC;
        """, tuple(params))
        rows = cur.fetchall()

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([
        "Company", "Academic Year", "Contacted At", "Channel",
        "Contact Person", "Subject", "Summary", "Outcome",
        "Next Followup", "Logged By"
    ])
    for r in rows:
        writer.writerow([
            r["company_name"], r["year_label"],
            r["contacted_at"].isoformat() if r.get("contacted_at") else "",
            r["channel"], r.get("contact_person") or "", r["subject"],
            r["summary"], r.get("outcome") or "",
            r["next_followup_date"].isoformat() if r.get("next_followup_date") else "",
            r.get("logged_by_name") or "",
        ])

    return Response(
        content=out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="company_communications.csv"'},
    )
