from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.auth import require_admin
from app.database import get_db
from app.services.eligibility_service import resolve_academic_year
from app.services.report_exports import render_report


router = APIRouter(prefix="/api/admin/annual-reports", tags=["annual reports"],
                   dependencies=[Depends(require_admin)])

ReportKind = Literal["summary", "selected", "joined", "higher-studies", "branches", "companies"]
PRIORITY = {"Offered": 0, "Accepted": 1, "Joined": 2}
SELECTION_NOTE = "Selected includes students with an Offered, Accepted or Joined placement. Each student counts once."
ADMISSION_NOTE = "Higher studies includes Admitted and Enrolled records. A student may appear in both outcome lists."
PACKAGE_NOTE = "Package statistics use each recorded annual package on an Offered, Accepted or Joined placement. Offers with no package are excluded."


def annual_data(year_id):
    with get_db() as cur:
        year = resolve_academic_year(cur, str(year_id))
        cur.execute("""
            SELECT u.id AS user_id, u.full_name, s.roll_number, s.study_year, s.is_graduated,
                   COALESCE(b.code, 'Unassigned') AS branch
            FROM student_academic_records s
            JOIN users u ON u.id=s.user_id AND u.role='student'
            LEFT JOIN branches b ON b.id=s.branch_id
            WHERE s.academic_year_id=%s
            ORDER BY u.full_name, u.id
        """, (year["id"],))
        students = list(cur.fetchall())
        cur.execute("""
            SELECT p.id, p.user_id, u.full_name, p.company_name, p.role_title, p.package_lpa, p.status
            FROM placement_records p
            JOIN users u ON u.id=p.user_id AND u.role='student'
            WHERE p.academic_year_id=%s AND p.status IN ('Offered','Accepted','Joined')
            ORDER BY u.full_name, u.id, p.id
        """, (year["id"],))
        offers = list(cur.fetchall())
        cur.execute("""
            SELECT h.user_id, u.full_name, h.institution, h.course, h.country, h.admission_year, h.status
            FROM higher_studies_records h
            JOIN users u ON u.id=h.user_id AND u.role='student'
            WHERE h.academic_year_id=%s AND h.status IN ('Admitted','Enrolled')
            ORDER BY u.full_name, u.id
        """, (year["id"],))
        admissions = list(cur.fetchall())
    return year["label"], students, offers, admissions


def money(value):
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def table(title, columns, rows):
    return {"title": title, "columns": columns, "rows": rows}


def build_report(kind, year, students, offers, admissions):
    people = {s["user_id"]: s for s in students}
    for offer in offers:
        people.setdefault(offer["user_id"], {
            "full_name": offer["full_name"], "branch": "Unassigned", "roll_number": None
        })
    for admission in admissions:
        people.setdefault(admission["user_id"], {
            "full_name": admission["full_name"], "branch": "Unassigned", "roll_number": None
        })
    by_student = defaultdict(list)
    by_company = defaultdict(list)
    for offer in offers:
        by_student[offer["user_id"]].append(offer)
        by_company[offer["company_name"].strip().casefold()].append(offer)

    joined = {p["user_id"] for p in offers if p["status"] == "Joined"}
    higher = {h["user_id"] for h in admissions}
    final_year = {s["user_id"] for s in students if s["study_year"] == 4}

    if kind in ("selected", "joined"):
        rows = []
        for user_id, choices in by_student.items():
            if kind == "joined":
                choices = [offer for offer in choices if offer["status"] == "Joined"]
                if not choices:
                    continue
            lead_offer = max(choices, key=lambda p: (PRIORITY[p["status"]], p["package_lpa"] or 0))
            student = people[user_id]
            rows.append([
                student["full_name"], student["roll_number"], student["branch"], lead_offer["status"],
                lead_offer["company_name"], lead_offer["role_title"], lead_offer["package_lpa"], len(choices),
            ])
        title = "Joined students" if kind == "joined" else "Selected students"
        view = table(title, ["Student", "Roll no.", "Branch", "Status", "Company", "Role",
                             "Package (LPA)", "Joined offers" if kind == "joined" else "Offers"], rows)
        notes = (["Each student with a Joined placement counts once. The highest recorded joined package is shown."]
                 if kind == "joined" else
                 [SELECTION_NOTE, "The list shows the most advanced offer per student. Ties use the highest recorded package."])
    elif kind == "higher-studies":
        rows = []
        for h in admissions:
            student = people[h["user_id"]]
            rows.append([
                student.get("full_name"), student.get("roll_number"), student.get("branch", "Unassigned"),
                h["institution"], h["course"], h["country"], h["admission_year"], h["status"]
            ])
        view = table("Higher studies students", ["Student", "Roll no.", "Branch", "Institution", "Course",
                                                "Country", "Admission year", "Status"], rows)
        notes = [ADMISSION_NOTE]
    elif kind == "companies":
        rows = [[entries[0]["company_name"], len({p["user_id"] for p in entries}),
                 len({p["user_id"] for p in entries if p["status"] == "Joined"}), len(entries)]
                for _, entries in sorted(by_company.items())]
        view = table("Company-wise placements", ["Company", "Selected students", "Joined students", "Offers"], rows)
        notes = [SELECTION_NOTE, "Students selected by several companies count once per company."]
    else:
        branch_fields = ["Branch", "Final-year students", "Selected students", "Joined students", "Higher studies"]
        members = defaultdict(set)
        for user_id, student in people.items():
            members[student["branch"]].add(user_id)
        branch_rows = [[branch, len(ids & final_year), len(ids & by_student.keys()), len(ids & joined), len(ids & higher)]
                       for branch, ids in sorted(members.items())]
        if kind == "branches":
            view = table("Branch-wise outcomes", branch_fields, branch_rows)
            notes = [SELECTION_NOTE, ADMISSION_NOTE]
        else:
            view = table("Annual summary", ["Metric", "Students"], [
                ["Final-year students", len(final_year)],
                ["Selected students", len(by_student)],
                ["Joined students", len(joined)],
                ["Higher studies", len(higher)],
            ])
            packages = [p["package_lpa"] for p in offers if p["package_lpa"] is not None and p["package_lpa"] > 0]
            metrics = [
                ["Highest", money(max(packages)) if packages else None],
                ["Lowest", money(min(packages)) if packages else None],
                ["Average", money(sum(packages) / len(packages)) if packages else None],
                ["Median", money(median(packages)) if packages else None],
            ]
            package_coverage = f"Packages recorded for {len(packages)} of {len(offers)} offers."
            return {"title": view["title"], "year": year, "package_coverage": package_coverage,
                    "tables": [view, table("Annual packages", ["Measure", "Package (LPA)"], metrics),
                               table("Branch-wise outcomes", branch_fields, branch_rows)],
                    "notes": [SELECTION_NOTE, ADMISSION_NOTE, PACKAGE_NOTE,
                              package_coverage + " LPA means lakh rupees per year."]}
    return {"title": view["title"], "year": year, "tables": [view], "notes": notes}


@router.get("")
def annual_report(academic_year_id: UUID, kind: ReportKind = "summary"):
    report = build_report(kind, *annual_data(academic_year_id))
    return JSONResponse(jsonable_encoder(report), headers={"Cache-Control": "private, no-store"})


@router.get("/download")
def download_report(academic_year_id: UUID, kind: ReportKind = "summary",
                    format: Literal["csv", "xlsx", "pdf"] = "csv"):
    report = build_report(kind, *annual_data(academic_year_id))
    media_types = {"csv": "text/csv; charset=utf-8",
                   "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   "pdf": "application/pdf"}
    safe_year = "".join(c for c in report["year"] if c.isascii() and (c.isalnum() or c in "-_")) or "academic-year"
    return Response(render_report(report, format), media_type=media_types[format], headers={
        "Content-Disposition": f'attachment; filename="{kind}-{safe_year}.{format}"',
        "Cache-Control": "private, no-store",
    })
