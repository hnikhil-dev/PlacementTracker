import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_int_list, to_json, to_utc_naive
from app.auth import get_optional_current_user, require_admin
from app.services.eligibility_service import (
    resolve_academic_year,
    get_year_policy,
    get_student_academic_record,
    get_student_offers_count,
    get_student_assessment_summary,
    evaluate_student_drive_eligibility,
    log_audit,
)

logger = logging.getLogger("placement-tracker.routers.internships")
router = APIRouter(prefix="/api", tags=["internships"])


class CreateInternshipRequest(BaseModel):
    company_name: str
    company_id: str | None = None
    academic_year_id: str | None = None
    role_title: str
    description: str | None = None
    stipend: str | None = None
    package_lpa: float | None = None
    duration: str | None = None
    mode: str | None = None
    type: str | None = "Internship"
    location: str | None = None
    required_skills: list[str] | str | None = None
    deadline: str | None = None
    min_tenth_pct: float | None = None
    min_twelfth_or_diploma_pct: float | None = None
    min_aggregate_pct: float | None = None
    max_active_atkt: int | None = None
    allowed_branches: list[str] | None = None
    allowed_study_years: list[int] | None = None
    allow_dse: bool = True
    allowed_batch_years: list[int] | None = None
    allow_higher_studies_override: bool | None = None
    allow_startup_override: bool | None = None
    is_active: bool = True


def calculate_match_ratio(user_verified_skills: list[str], required_skills: list[str]) -> dict:
    verified = [s.strip().lower() for s in (user_verified_skills or []) if s.strip()]
    required = [s.strip() for s in (required_skills or []) if s.strip()]

    if not required:
        return {
            "matchRatio": 100.0,
            "matchPercentage": 100,
            "matchedSkills": [],
            "missingSkills": [],
            "matchedCount": 0,
            "totalRequired": 0,
            "isPerfectMatch": True,
            "isGoodMatch": False,
            "isPartialMatch": False,
            "isPoorMatch": False
        }

    matched_skills = []
    missing_skills = []

    for req in required:
        req_lower = req.lower()
        is_matched = any(
            v == req_lower or v in req_lower or req_lower in v
            for v in verified
        )
        if is_matched:
            matched_skills.append(req)
        else:
            missing_skills.append(req)

    matched_count = len(matched_skills)
    total_required = len(required)

    ratio = (matched_count / total_required) * 100.0
    percentage = round(ratio)

    return {
        "matchRatio": round(ratio, 2),
        "matchPercentage": percentage,
        "matchedSkills": matched_skills,
        "missingSkills": missing_skills,
        "matchedCount": matched_count,
        "totalRequired": total_required,
        "isPerfectMatch": (percentage == 100),
        "isGoodMatch": (70 <= percentage < 100),
        "isPartialMatch": (40 <= percentage < 70),
        "isPoorMatch": (percentage < 40)
    }


def calculate_expectation_match(student_record: dict | None, job: dict) -> dict:
    """Computes expectation match score against preferred companies, locations, and package LPA (PRD 4.5)."""
    if not student_record:
        return {"score": 0, "companyMatch": False, "locationMatch": False, "packageMatch": False, "highlights": []}

    exp_companies = [c.strip().lower() for c in (student_record.get("expected_companies") or []) if c.strip()]
    exp_locations = [l.strip().lower() for l in (student_record.get("expected_locations") or []) if l.strip()]
    exp_pkg = student_record.get("expected_package_lpa")

    job_company = (job.get("company_name") or "").strip().lower()
    job_location = (job.get("location") or "").strip().lower()
    job_mode = (job.get("mode") or "").strip().lower()
    job_pkg = job.get("package_lpa")

    company_match = bool(exp_companies and any(c in job_company or job_company in c for c in exp_companies))
    location_match = bool(
        exp_locations and (
            job_mode == "remote"
            or any(loc in job_location or job_location in loc for loc in exp_locations if job_location)
        )
    )
    package_match = bool(
        exp_pkg is not None and job_pkg is not None and float(job_pkg) >= float(exp_pkg)
    )

    highlights = []
    score = 0
    if company_match:
        score += 40
        highlights.append("Target Company")
    if location_match:
        score += 30
        highlights.append("Preferred Location")
    if package_match:
        score += 30
        highlights.append("Meets Expected LPA")

    return {
        "score": score,
        "companyMatch": company_match,
        "locationMatch": location_match,
        "packageMatch": package_match,
        "highlights": highlights,
    }


def format_job_dto(
    job: dict,
    current_user: dict | None,
    student_record: dict | None = None,
    policy: dict | None = None,
    assessment_summary: dict | None = None,
    offers_count: int = 0,
) -> dict:
    req_skills = parse_skills(job.get("required_skills"))

    match_info = None
    eligibility = None
    expectation_match = None

    if current_user and current_user.get("role", "").lower() == "student":
        match_info = calculate_match_ratio(current_user.get("verified_skills"), req_skills)
        if policy is not None:
            eligibility = evaluate_student_drive_eligibility(
                student_record=student_record,
                policy=policy,
                internship=job,
                assessment_summary=assessment_summary or {},
                offers_count=offers_count,
                override=False,
            )
            expectation_match = calculate_expectation_match(student_record, job)

    deadline_str = None
    if job.get("deadline"):
        dl = job["deadline"]
        deadline_str = dl.isoformat() if hasattr(dl, "isoformat") else str(dl)

    posted_str = None
    if job.get("posted_at"):
        pa = job["posted_at"]
        posted_str = pa.isoformat() if hasattr(pa, "isoformat") else str(pa)

    return {
        "id": str(job["id"]),
        "academic_year_id": str(job["academic_year_id"]) if job.get("academic_year_id") else None,
        "company_id": str(job["company_id"]) if job.get("company_id") else None,
        "company_name": job.get("company_name"),
        "role_title": job.get("role_title"),
        "description": job.get("description"),
        "stipend": job.get("stipend"),
        "package_lpa": float(job["package_lpa"]) if job.get("package_lpa") is not None else None,
        "duration": job.get("duration"),
        "mode": job.get("mode"),
        "type": job.get("type") or "Internship",
        "location": job.get("location"),
        "required_skills": req_skills,
        "deadline": deadline_str,
        "posted_at": posted_str,
        "min_tenth_pct": float(job["min_tenth_pct"]) if job.get("min_tenth_pct") is not None else None,
        "min_twelfth_or_diploma_pct": float(job["min_twelfth_or_diploma_pct"]) if job.get("min_twelfth_or_diploma_pct") is not None else None,
        "min_aggregate_pct": float(job["min_aggregate_pct"]) if job.get("min_aggregate_pct") is not None else 60.0,
        "max_active_atkt": int(job["max_active_atkt"]) if job.get("max_active_atkt") is not None else 0,
        "allowed_branches": parse_skills(job.get("allowed_branches")),
        "allowed_study_years": parse_int_list(job.get("allowed_study_years")),
        "allow_dse": bool(job.get("allow_dse", True)),
        "allowed_batch_years": parse_int_list(job.get("allowed_batch_years")),
        "allow_higher_studies_override": job.get("allow_higher_studies_override"),
        "allow_startup_override": job.get("allow_startup_override"),
        "is_active": bool(job.get("is_active", True)),
        "matchInfo": match_info,
        "eligibility": eligibility,
        "expectationMatch": expectation_match,
        "source_table": "internships",
        "apply_enabled": True if eligibility is None else bool(eligibility.get("eligible")),
    }


@router.get("/internships")
def get_all_internships(
    academic_year_id: str | None = Query(None),
    include_inactive: bool = Query(False),
    current_user: dict | None = Depends(get_optional_current_user),
):
    is_staff = bool(current_user and current_user.get("role", "").lower() in ("admin", "exam_section"))
    is_student = bool(current_user and current_user.get("role", "").lower() == "student")

    with get_db() as cur:
        # Students always see only the active Academic Year
        target_year = resolve_academic_year(cur, academic_year_id if is_staff else None)
        policy = get_year_policy(cur, target_year["id"])

        active_filter = "" if (is_staff and include_inactive) else "AND COALESCE(is_active, TRUE) = TRUE"
        cur.execute(f"""
            SELECT *
            FROM internships
            WHERE academic_year_id = %s
            {active_filter}
            ORDER BY posted_at DESC;
        """, (target_year["id"],))
        jobs = cur.fetchall()

        student_record = None
        assessment_summary = None
        offers_count = 0
        if is_student:
            student_record = get_student_academic_record(cur, current_user["id"], target_year["id"])
            assessment_summary = get_student_assessment_summary(cur, current_user["id"], target_year["id"])
            offers_count = get_student_offers_count(cur, current_user["id"], target_year["id"])

    dtos = [
        format_job_dto(job, current_user, student_record, policy, assessment_summary, offers_count)
        for job in jobs
    ]

    if is_student:
        dtos.sort(
            key=lambda x: (
                1 if (x.get("eligibility") and x["eligibility"].get("eligible")) else 0,
                x["matchInfo"]["matchPercentage"] if x.get("matchInfo") else 0,
                x["expectationMatch"]["score"] if x.get("expectationMatch") else 0,
                x["posted_at"] or "",
            ),
            reverse=True,
        )

    return dtos


@router.get("/internships/search")
def search_internships(
    q: str | None = Query(None),
    mode: str | None = Query(None),
    type: str | None = Query(None),
    academic_year_id: str | None = Query(None),
    current_user: dict | None = Depends(get_optional_current_user),
):
    all_jobs = get_all_internships(academic_year_id=academic_year_id, include_inactive=False, current_user=current_user)
    term = q.strip().lower() if q and q.strip() else None

    results = []
    for job in all_jobs:
        if mode and mode.lower() != "all" and (job.get("mode") or "").lower() != mode.lower():
            continue
        if type and type.lower() != "all":
            jt = (job.get("type") or "").lower()
            if type.lower() == "job":
                if "full" not in jt and "job" not in jt:
                    continue
            elif jt != type.lower():
                continue

        if term:
            company = (job.get("company_name") or "").lower()
            role = (job.get("role_title") or "").lower()
            skills = [s.lower() for s in (job.get("required_skills") or [])]
            if not (term in company or term in role or any(term in sk for sk in skills)):
                continue

        results.append(job)

    return results


@router.post("/internships", status_code=status.HTTP_201_CREATED)
def create_internship(
    req: CreateInternshipRequest,
    current_user: dict = Depends(require_admin),
):
    if not req.company_name or not req.role_title:
        raise HTTPException(status_code=400, detail="Company name and role title are required.")

    skills_list = []
    if isinstance(req.required_skills, list):
        skills_list = [s.strip() for s in req.required_skills if s and s.strip()]
    elif isinstance(req.required_skills, str):
        skills_list = [s.strip() for s in req.required_skills.split(",") if s.strip()]

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        policy = get_year_policy(cur, year["id"])

        # Loophole 2.6: Global policy sets the floor for academic cutoffs
        global_min_agg = float(policy.get("min_aggregate_pct") or 60.0)
        global_max_atkt = int(policy.get("max_active_atkt") if policy.get("max_active_atkt") is not None else 0)

        min_agg = float(req.min_aggregate_pct) if req.min_aggregate_pct is not None else global_min_agg
        if min_agg < global_min_agg:
            raise HTTPException(
                status_code=400,
                detail=f"Drive min_aggregate_pct ({min_agg}%) cannot be lower than the Academic Year global policy baseline ({global_min_agg}%)."
            )

        max_atkt = int(req.max_active_atkt) if req.max_active_atkt is not None else global_max_atkt
        if max_atkt > global_max_atkt:
            raise HTTPException(
                status_code=400,
                detail=f"Drive max_active_atkt ({max_atkt}) cannot be looser than the Academic Year global policy ({global_max_atkt})."
            )

        # Resolve or create company record
        comp_id = None
        comp_name = req.company_name.strip()
        if req.company_id:
            try:
                c_uuid = str(uuid.UUID(req.company_id))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid company_id.")
            cur.execute("SELECT id, name FROM companies WHERE id = %s;", (c_uuid,))
            c_row = cur.fetchone()
            if not c_row:
                raise HTTPException(status_code=404, detail="Selected company not found.")
            comp_id = str(c_row["id"])
            comp_name = c_row["name"]
        else:
            cur.execute("SELECT id FROM companies WHERE LOWER(name) = LOWER(%s) LIMIT 1;", (comp_name,))
            existing_comp = cur.fetchone()
            if existing_comp:
                comp_id = str(existing_comp["id"])
            else:
                comp_id = str(uuid.uuid4())
                cur.execute("""
                    INSERT INTO companies (id, name, location, relationship_status)
                    VALUES (%s, %s, %s, 'Active');
                """, (comp_id, comp_name, req.location))

        new_id = str(uuid.uuid4())
        now = to_utc_naive(datetime.datetime.now(datetime.timezone.utc))
        cur.execute("""
            INSERT INTO internships (
                id, academic_year_id, company_id, company_name, role_title, description,
                stipend, package_lpa, duration, mode, type, location, required_skills, deadline,
                posted_at, min_tenth_pct, min_twelfth_or_diploma_pct, min_aggregate_pct,
                max_active_atkt, allowed_branches, allowed_study_years, allow_dse,
                allowed_batch_years, allow_higher_studies_override, allow_startup_override, is_active
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s
            );
        """, (
            new_id, year["id"], comp_id, comp_name, req.role_title.strip(), req.description,
            req.stipend, req.package_lpa, req.duration, req.mode, req.type or "Internship",
            req.location, to_json(skills_list), req.deadline or None, now,
            req.min_tenth_pct, req.min_twelfth_or_diploma_pct, min_agg,
            max_atkt, to_json([b.strip().upper() for b in (req.allowed_branches or []) if b.strip()]),
            to_json(req.allowed_study_years or []), bool(req.allow_dse),
            to_json(req.allowed_batch_years or []), req.allow_higher_studies_override,
            req.allow_startup_override, bool(req.is_active)
        ))
        cur.execute("SELECT * FROM internships WHERE id = %s;", (new_id,))
        saved = cur.fetchone()
        log_audit(
            cur, year["id"], "internship", new_id, "CREATE_DRIVE",
            None, {"company_name": comp_name, "role_title": req.role_title.strip()}, str(current_user["id"])
        )

    return {
        "message": "Internship posted successfully!",
        "data": format_job_dto(saved, None)
    }


@router.put("/internships/{internship_id}")
def update_internship(
    internship_id: str,
    req: CreateInternshipRequest,
    current_user: dict = Depends(require_admin),
):
    try:
        i_id = str(uuid.UUID(internship_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid internship ID.")

    skills_list = (
        [s.strip() for s in req.required_skills if s and s.strip()]
        if isinstance(req.required_skills, list)
        else [s.strip() for s in (req.required_skills or "").split(",") if s.strip()]
    )

    with get_db() as cur:
        cur.execute("SELECT * FROM internships WHERE id = %s;", (i_id,))
        existing = cur.fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Drive not found.")

        year_id = str(existing["academic_year_id"]) if existing.get("academic_year_id") else resolve_academic_year(cur, None)["id"]
        policy = get_year_policy(cur, year_id)
        global_min_agg = float(policy.get("min_aggregate_pct") or 60.0)
        global_max_atkt = int(policy.get("max_active_atkt") if policy.get("max_active_atkt") is not None else 0)

        min_agg = float(req.min_aggregate_pct) if req.min_aggregate_pct is not None else float(existing.get("min_aggregate_pct") or global_min_agg)
        if min_agg < global_min_agg:
            raise HTTPException(status_code=400, detail=f"min_aggregate_pct cannot be below global policy ({global_min_agg}%).")
        max_atkt = int(req.max_active_atkt) if req.max_active_atkt is not None else int(existing.get("max_active_atkt") or 0)
        if max_atkt > global_max_atkt:
            raise HTTPException(status_code=400, detail=f"max_active_atkt cannot exceed global policy ({global_max_atkt}).")

        cur.execute("""
            UPDATE internships
            SET company_name = %s,
                role_title = %s,
                description = %s,
                stipend = %s,
                package_lpa = %s,
                duration = %s,
                mode = %s,
                type = %s,
                location = %s,
                required_skills = %s,
                deadline = %s,
                min_tenth_pct = %s,
                min_twelfth_or_diploma_pct = %s,
                min_aggregate_pct = %s,
                max_active_atkt = %s,
                allowed_branches = %s,
                allowed_study_years = %s,
                allow_dse = %s,
                allowed_batch_years = %s,
                allow_higher_studies_override = %s,
                allow_startup_override = %s,
                is_active = %s
            WHERE id = %s;
        """, (
            req.company_name.strip(), req.role_title.strip(), req.description,
            req.stipend, req.package_lpa, req.duration, req.mode, req.type or "Internship",
            req.location, to_json(skills_list), req.deadline or None,
            req.min_tenth_pct, req.min_twelfth_or_diploma_pct, min_agg, max_atkt,
            to_json([b.strip().upper() for b in (req.allowed_branches or []) if b.strip()]),
            to_json(req.allowed_study_years or []), bool(req.allow_dse), to_json(req.allowed_batch_years or []),
            req.allow_higher_studies_override, req.allow_startup_override, bool(req.is_active),
            i_id,
        ))
        cur.execute("SELECT * FROM internships WHERE id = %s;", (i_id,))
        updated = cur.fetchone()

    return {"status": "success", "data": format_job_dto(updated, None)}
