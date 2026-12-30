import csv
import io
import json
import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_json_col, to_json, to_utc_naive, in_placeholders
from app.auth import hash_password, require_admin
from app.routers.applications import build_resume_snapshot
from app.services.eligibility_service import (
    resolve_academic_year,
    get_year_policy,
    get_student_academic_record,
    get_student_offers_count,
    get_cohort_assessment_summaries,
    get_student_assessment_summary,
    evaluate_student_drive_eligibility,
    log_audit,
    create_notification,
)

logger = logging.getLogger("placement-tracker.routers.admin")
router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


class VerifyStudentRequest(BaseModel):
    college_verified: bool


class AdminCreateApplicationRequest(BaseModel):
    student_id: str
    internship_id: str
    override: bool = False
    override_reason: str | None = None


class AdminBulkApplicationRequest(BaseModel):
    student_ids: list[str]
    internship_id: str
    override: bool = False
    override_reason: str | None = None


class UpdatePolicyRequest(BaseModel):
    academic_year_id: str | None = None
    min_aggregate_pct: float = 60.0
    max_active_atkt: int = 0
    max_offers_per_student: int = 2
    allow_higher_studies: bool = False
    allow_startup: bool = False
    require_mock_interview_pass: bool = True
    min_mock_interview_pct: float = 60.0
    require_language_test_pass: bool = True
    min_language_test_pct: float = 60.0
    require_aptitude_pass: bool = True
    min_aptitude_avg_pct: float = 60.0
    waive_unscheduled_training_gate: bool = True
    aptitude_frequency: str = "Bi-weekly"
    ranking_weights: dict | None = None


class CreateExamSectionUserRequest(BaseModel):
    full_name: str
    email: str
    password: str


class UpdateUserStatusRequest(BaseModel):
    is_active: bool


class AdminResetPasswordRequest(BaseModel):
    new_password: str


def _query_filtered_students(
    cur,
    year_id: str,
    policy: dict,
    branch_ids: list[str] | None = None,
    study_years: list[int] | None = None,
    dse_mode: str | None = None,  # "all" | "regular" | "dse"
    batch_year: int | None = None,
    min_tenth: float | None = None,
    min_twelfth_or_diploma: float | None = None,
    min_aggregate: float | None = None,
    min_cgpa: float | None = None,
    atkt_filter: str | None = None,  # "all" | "zero" | "carrying"
    verification_status: str | None = None,
    career_preference: str | None = None,
    consent_filter: str | None = None,  # "all" | "signed" | "unsigned"
    english_gradation: str | None = None,
    assessment_status: str | None = None,  # "all" | "qualified" | "needs_grooming" | "failed_mock"
    offer_count_filter: str | None = None,  # "all" | "0" | "1" | "2_maxed"
    required_skills: list[str] | None = None,
    preferred_location: str | None = None,
    max_expected_package: float | None = None,
    match_drive_id: str | None = None,
    q: str | None = None,
) -> list[dict]:
    drive_row = None
    if match_drive_id:
        try:
            d_uuid = str(uuid.UUID(match_drive_id))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid match_drive_id.")
        cur.execute("SELECT * FROM internships WHERE id = %s;", (d_uuid,))
        drive_row = cur.fetchone()
        if not drive_row:
            raise HTTPException(status_code=404, detail="Drive not found for Match to Drive preset.")

    where = ["u.role = 'student'", "sar.academic_year_id = %s", "sar.is_graduated = FALSE"]
    params: list = [year_id]

    if branch_ids:
        where.append(f"sar.branch_id IN ({in_placeholders(branch_ids)})")
        params.extend(branch_ids)
    if study_years:
        where.append(f"sar.study_year IN ({in_placeholders(study_years)})")
        params.extend(study_years)
    if dse_mode == "regular":
        where.append("sar.is_dse = FALSE")
    elif dse_mode == "dse":
        where.append("sar.is_dse = TRUE")
    if batch_year is not None:
        where.append("sar.batch_year = %s")
        params.append(batch_year)
    if min_tenth is not None:
        where.append("sar.tenth_pct >= %s")
        params.append(min_tenth)
    if min_twelfth_or_diploma is not None:
        where.append("((sar.is_dse = FALSE AND sar.twelfth_pct >= %s) OR (sar.is_dse = TRUE AND sar.diploma_pct >= %s))")
        params.extend([min_twelfth_or_diploma, min_twelfth_or_diploma])
    if min_aggregate is not None:
        where.append("sar.aggregate_pct >= %s")
        params.append(min_aggregate)
    if min_cgpa is not None:
        where.append("sar.cgpa >= %s")
        params.append(min_cgpa)
    if atkt_filter == "zero":
        where.append("sar.active_atkt_count = 0")
    elif atkt_filter == "carrying":
        where.append("COALESCE(sar.active_atkt_count, 0) > 0")
    if verification_status:
        where.append("sar.verification_status = %s")
        params.append(verification_status)
    if career_preference:
        where.append("sar.career_preference = %s")
        params.append(career_preference)
    if consent_filter == "signed":
        where.append("sar.consent_signed = TRUE")
    elif consent_filter == "unsigned":
        where.append("sar.consent_signed = FALSE")
    if english_gradation:
        where.append("sar.english_gradation = %s")
        params.append(english_gradation)
    if max_expected_package is not None:
        where.append("(sar.expected_package_lpa IS NULL OR sar.expected_package_lpa <= %s)")
        params.append(max_expected_package)
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(LOWER(u.full_name) LIKE LOWER(%s) OR LOWER(u.email) LIKE LOWER(%s) OR LOWER(COALESCE(sar.roll_number, '')) LIKE LOWER(%s))")
        params.extend([like, like, like])

    cur.execute(f"""
        WITH app_agg AS (
            SELECT
                a.user_id,
                COUNT(CASE WHEN a.status = 'Offered' THEN 1 END) AS offers_count,
                COUNT(a.id) AS total_applications
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE i.academic_year_id = %s
            GROUP BY a.user_id
        )
        SELECT
            sar.*,
            u.full_name, u.email, u.skills, u.verified_skills, u.college_verified,
            COALESCE(u.is_active, TRUE) AS user_is_active, u.created_at AS user_created_at,
            b.code AS branch_code, b.name AS branch_name,
            COALESCE(aa.offers_count, 0) + (
                SELECT COUNT(*) FROM placement_records p
                WHERE p.academic_year_id=sar.academic_year_id AND p.user_id=u.id
                  AND p.application_id IS NULL AND p.status IN ('Offered','Accepted','Joined')
            ) AS offers_count,
            COALESCE(aa.total_applications, 0) AS total_applications
        FROM student_academic_records sar
        JOIN users u ON u.id = sar.user_id
        LEFT JOIN branches b ON b.id = sar.branch_id
        LEFT JOIN app_agg aa ON aa.user_id = u.id
        WHERE {' AND '.join(where)}
        ORDER BY u.full_name ASC;
    """, tuple([year_id] + params))
    rows = cur.fetchall()

    summaries = get_cohort_assessment_summaries(cur, year_id)
    max_offers = int(policy.get("max_offers_per_student") or 2)
    req_skills_lower = [s.strip().lower() for s in (required_skills or []) if s.strip()]
    pref_loc_lower = preferred_location.strip().lower() if preferred_location and preferred_location.strip() else None

    result = []
    for r in rows:
        uid = str(r["user_id"])
        offers_cnt = int(r["offers_count"] or 0)
        v_skills = parse_skills(r.get("verified_skills"))
        all_skills = parse_skills(r.get("skills"))
        exp_locs = parse_skills(r.get("expected_locations"))
        exp_comps = parse_skills(r.get("expected_companies"))
        asum = summaries.get(uid, {})

        # Offer count filter
        if offer_count_filter == "0" and offers_cnt != 0:
            continue
        if offer_count_filter == "1" and offers_cnt != 1:
            continue
        if offer_count_filter == "2_maxed" and offers_cnt < max_offers:
            continue

        # Required verified skills filter
        if req_skills_lower:
            v_lower = {s.lower() for s in v_skills}
            if not all(req_s in v_lower for req_s in req_skills_lower):
                continue

        # Preferred location filter
        if pref_loc_lower:
            if not any(pref_loc_lower in loc.lower() for loc in exp_locs):
                continue

        # Assessment status filter
        min_mock = float(policy.get("min_mock_interview_pct") or 60.0)
        mock_pct = asum.get("mock_pct")
        mock_cnt = asum.get("mock_count", 0)
        post_ok = asum.get("post_training_after_completion") or asum.get("post_training_passed")
        mock_qualified = (mock_cnt > 0 and (float(mock_pct or 0) >= min_mock or post_ok))

        if assessment_status == "qualified":
            if not mock_qualified:
                continue
        elif assessment_status == "needs_grooming":
            if not (mock_cnt > 0 and float(mock_pct or 0) < min_mock and not post_ok):
                continue
        elif assessment_status == "failed_mock":
            if not (mock_cnt > 0 and float(mock_pct or 0) < min_mock):
                continue

        # Build record dict for drive matching
        rec_dict = dict(r)
        rec_dict["id"] = str(r["id"])
        rec_dict["user_id"] = uid
        rec_dict["academic_year_id"] = str(r["academic_year_id"])

        drive_elig = None
        if drive_row is not None:
            drive_elig = evaluate_student_drive_eligibility(
                student_record=rec_dict,
                policy=policy,
                internship=dict(drive_row),
                assessment_summary=asum,
                offers_count=offers_cnt,
                override=False,
            )
            if not drive_elig["eligible"]:
                continue

        result.append({
            "id": uid,
            "record_id": str(r["id"]),
            "full_name": r["full_name"],
            "email": r["email"],
            "roll_number": r.get("roll_number") or "",
            "branch_id": str(r["branch_id"]) if r.get("branch_id") else None,
            "branch_code": r.get("branch_code") or "",
            "branch_name": r.get("branch_name") or "",
            "department": r.get("branch_code") or "",
            "study_year": r.get("study_year"),
            "is_dse": bool(r.get("is_dse")),
            "batch_year": r.get("batch_year") or 0,
            "tenth_pct": float(r["tenth_pct"]) if r.get("tenth_pct") is not None else None,
            "twelfth_pct": float(r["twelfth_pct"]) if r.get("twelfth_pct") is not None else None,
            "diploma_pct": float(r["diploma_pct"]) if r.get("diploma_pct") is not None else None,
            "aggregate_pct": float(r["aggregate_pct"]) if r.get("aggregate_pct") is not None else None,
            "cgpa": float(r["cgpa"]) if r.get("cgpa") is not None else 0.0,
            "active_atkt_count": r.get("active_atkt_count"),
            "verification_status": r.get("verification_status") or "Pending",
            "marks_locked": bool(r.get("marks_locked")),
            "college_verified": (r.get("verification_status") == "Verified") or bool(r.get("college_verified")),
            "is_active": bool(r.get("user_is_active", True)),
            "career_preference": r.get("career_preference") or "Placement",
            "is_already_employed": bool(r.get("is_already_employed")),
            "consent_signed": bool(r.get("consent_signed")),
            "english_gradation": r.get("english_gradation") or "",
            "expected_companies": exp_comps,
            "expected_locations": exp_locs,
            "expected_package_lpa": float(r["expected_package_lpa"]) if r.get("expected_package_lpa") is not None else None,
            "verified_skills": v_skills,
            "skills": all_skills,
            "offers_count": offers_cnt,
            "total_applications": int(r.get("total_applications") or 0),
            "assessment_summary": asum,
            "drive_eligibility": drive_elig,
            "created_at": r["user_created_at"].isoformat() if r.get("user_created_at") else None,
        })

    return result


@router.get("/students")
def list_students(academic_year_id: str | None = Query(None)):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
        students = _query_filtered_students(cur, year["id"], policy)
    return {"status": "success", "academic_year": year, "data": students}


@router.get("/students/filter")
def filter_students(
    academic_year_id: str | None = Query(None),
    branch_ids: str | None = Query(None),
    study_years: str | None = Query(None),
    dse_mode: str | None = Query(None),
    batch_year: int | None = Query(None),
    min_tenth: float | None = Query(None),
    min_twelfth_or_diploma: float | None = Query(None),
    min_aggregate: float | None = Query(None),
    min_cgpa: float | None = Query(None),
    atkt_filter: str | None = Query(None),
    verification_status: str | None = Query(None),
    career_preference: str | None = Query(None),
    consent_filter: str | None = Query(None),
    english_gradation: str | None = Query(None),
    assessment_status: str | None = Query(None),
    offer_count_filter: str | None = Query(None),
    required_skills: str | None = Query(None),
    preferred_location: str | None = Query(None),
    max_expected_package: float | None = Query(None),
    match_drive_id: str | None = Query(None),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
):
    b_list = [b.strip() for b in branch_ids.split(",") if b.strip()] if branch_ids else None
    sy_list = [int(y.strip()) for y in study_years.split(",") if y.strip().isdigit()] if study_years else None
    sk_list = [s.strip() for s in required_skills.split(",") if s.strip()] if required_skills else None

    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
        students = _query_filtered_students(
            cur, year["id"], policy,
            branch_ids=b_list, study_years=sy_list, dse_mode=dse_mode, batch_year=batch_year,
            min_tenth=min_tenth, min_twelfth_or_diploma=min_twelfth_or_diploma,
            min_aggregate=min_aggregate, min_cgpa=min_cgpa, atkt_filter=atkt_filter,
            verification_status=verification_status, career_preference=career_preference,
            consent_filter=consent_filter, english_gradation=english_gradation,
            assessment_status=assessment_status, offer_count_filter=offer_count_filter,
            required_skills=sk_list, preferred_location=preferred_location,
            max_expected_package=max_expected_package, match_drive_id=match_drive_id, q=q,
        )

    total = len(students)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    paged = students[start:start + page_size]

    return {
        "status": "success",
        "academic_year": year,
        "count": total,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "data": paged,
    }


@router.get("/students/export")
def export_filtered_students_csv(
    academic_year_id: str | None = Query(None),
    branch_ids: str | None = Query(None),
    study_years: str | None = Query(None),
    dse_mode: str | None = Query(None),
    batch_year: int | None = Query(None),
    min_tenth: float | None = Query(None),
    min_twelfth_or_diploma: float | None = Query(None),
    min_aggregate: float | None = Query(None),
    min_cgpa: float | None = Query(None),
    atkt_filter: str | None = Query(None),
    verification_status: str | None = Query(None),
    career_preference: str | None = Query(None),
    consent_filter: str | None = Query(None),
    english_gradation: str | None = Query(None),
    assessment_status: str | None = Query(None),
    offer_count_filter: str | None = Query(None),
    required_skills: str | None = Query(None),
    preferred_location: str | None = Query(None),
    max_expected_package: float | None = Query(None),
    match_drive_id: str | None = Query(None),
    q: str | None = Query(None),
):
    b_list = [b.strip() for b in branch_ids.split(",") if b.strip()] if branch_ids else None
    sy_list = [int(y.strip()) for y in study_years.split(",") if y.strip().isdigit()] if study_years else None
    sk_list = [s.strip() for s in required_skills.split(",") if s.strip()] if required_skills else None

    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
        students = _query_filtered_students(
            cur, year["id"], policy,
            branch_ids=b_list, study_years=sy_list, dse_mode=dse_mode, batch_year=batch_year,
            min_tenth=min_tenth, min_twelfth_or_diploma=min_twelfth_or_diploma,
            min_aggregate=min_aggregate, min_cgpa=min_cgpa, atkt_filter=atkt_filter,
            verification_status=verification_status, career_preference=career_preference,
            consent_filter=consent_filter, english_gradation=english_gradation,
            assessment_status=assessment_status, offer_count_filter=offer_count_filter,
            required_skills=sk_list, preferred_location=preferred_location,
            max_expected_package=max_expected_package, match_drive_id=match_drive_id, q=q,
        )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Name", "Email", "Roll No", "Branch", "Study Year", "DSE", "Batch Year",
        "10th %", "12th %", "Diploma %", "Aggregate %", "CGPA", "Active ATKTs",
        "Exam Status", "Career Track", "Consent Signed", "English Gradation",
        "Mock Interview %", "Language %", "Aptitude Avg %", "Offers", "Verified Skills"
    ])
    for s in students:
        asum = s.get("assessment_summary") or {}
        writer.writerow([
            s["full_name"], s["email"], s["roll_number"], s["branch_code"],
            s["study_year"], "Yes" if s["is_dse"] else "No", s["batch_year"],
            s["tenth_pct"], s["twelfth_pct"], s["diploma_pct"], s["aggregate_pct"],
            s["cgpa"], s["active_atkt_count"], s["verification_status"],
            s["career_preference"], "Yes" if s["consent_signed"] else "No",
            s["english_gradation"], asum.get("best_interview_pct"), asum.get("language_pct"),
            asum.get("aptitude_avg"), s["offers_count"], ", ".join(s["verified_skills"]),
        ])

    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="students_{year["label"]}.csv"'},
    )


@router.get("/rankings")
def get_student_rankings(
    academic_year_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
):
    """
    Composite Ranking Formula (PRD 4.4 + Loopholes 2.8 & 4.2):
    All counts, verification status, and assessment scores are strictly scoped to academic_year_id
    and aggregated in a single SQL CTE using configurable weights from placement_policies.
    """
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
        w = policy.get("ranking_weights") or {}
        w_cgpa = float(w.get("cgpa", 10))
        w_skills = float(w.get("verified_skills", 8))
        w_mock = float(w.get("mock_interview", 0.4))
        w_lang = float(w.get("language_test", 0.2))
        w_apt = float(w.get("aptitude_avg", 0.4))
        w_offers = float(w.get("offers", 25))
        w_short = float(w.get("shortlisted", 10))
        w_apps = float(w.get("applications", 2))
        w_cv = float(w.get("college_verified", 5))

        cur.execute("""
            WITH app_stats AS (
                SELECT
                    a.user_id,
                    COUNT(a.id) AS total_applications,
                    COUNT(CASE WHEN a.status = 'Offered' THEN 1 END) AS offers_count,
                    COUNT(CASE WHEN a.status = 'Shortlisted' THEN 1 END) AS shortlisted_count,
                    COUNT(CASE WHEN a.status = 'Rejected' THEN 1 END) AS rejected_count
                FROM applications a
                JOIN internships i ON i.id = a.internship_id
                WHERE i.academic_year_id = %s
                GROUP BY a.user_id
            ),
            manual_offers AS (
                SELECT user_id, COUNT(*) AS n FROM placement_records
                WHERE academic_year_id=%s AND application_id IS NULL
                  AND status IN ('Offered','Accepted','Joined')
                GROUP BY user_id
            ),
            assess_ranked AS (
                SELECT
                    ar.user_id,
                    ar.assessment_type,
                    ar.percentage,
                    ROW_NUMBER() OVER (
                        PARTITION BY ar.user_id, ar.assessment_type
                        ORDER BY ar.conducted_on DESC, ar.created_at DESC
                    ) AS rn
                FROM assessment_records ar
                WHERE ar.academic_year_id = %s
            ),
            assess_agg AS (
                SELECT
                    user_id,
                    MAX(CASE WHEN assessment_type IN ('Mock Interview', 'Post-Training Interview Test') THEN percentage ELSE 0 END) AS best_interview_pct,
                    MAX(CASE WHEN assessment_type = 'Language & Soft-Skills' AND rn = 1 THEN percentage ELSE 0 END) AS latest_lang_pct
                FROM assess_ranked
                GROUP BY user_id
            ),
            apt_agg AS (
                SELECT
                    user_id,
                    COALESCE(AVG(percentage), 0) AS aptitude_avg_pct
                FROM assessment_records
                WHERE academic_year_id = %s AND assessment_type = 'Aptitude Mock Test'
                GROUP BY user_id
            )
            SELECT
                u.id AS id,
                u.full_name AS full_name,
                u.email AS email,
                COALESCE(b.code, '') AS department,
                COALESCE(b.name, '') AS branch_name,
                sar.study_year,
                sar.is_dse,
                sar.batch_year AS batch_year,
                COALESCE(sar.cgpa, 0) AS cgpa,
                sar.aggregate_pct,
                COALESCE(JSON_LENGTH(COALESCE(u.verified_skills, JSON_ARRAY())), 0) AS verified_skills_count,
                u.verified_skills AS verified_skills,
                (sar.verification_status = 'Verified') AS college_verified,
                COALESCE(aps.total_applications, 0) AS total_applications,
                COALESCE(aps.offers_count, 0) + COALESCE(mo.n, 0) AS offers_count,
                COALESCE(aps.shortlisted_count, 0) AS shortlisted_count,
                COALESCE(aps.rejected_count, 0) AS rejected_count,
                COALESCE(aa.best_interview_pct, 0) AS best_interview_pct,
                COALESCE(aa.latest_lang_pct, 0) AS latest_lang_pct,
                COALESCE(apt.aptitude_avg_pct, 0) AS aptitude_avg_pct,
                (
                    COALESCE(sar.cgpa, 0) * %s +
                    COALESCE(JSON_LENGTH(COALESCE(u.verified_skills, JSON_ARRAY())), 0) * %s +
                    COALESCE(aa.best_interview_pct, 0) * %s +
                    COALESCE(aa.latest_lang_pct, 0) * %s +
                    COALESCE(apt.aptitude_avg_pct, 0) * %s +
                    (COALESCE(aps.offers_count, 0) + COALESCE(mo.n, 0)) * %s +
                    COALESCE(aps.shortlisted_count, 0) * %s +
                    COALESCE(aps.total_applications, 0) * %s +
                    CASE WHEN sar.verification_status = 'Verified' THEN %s ELSE 0 END
                ) AS ranking_score
            FROM student_academic_records sar
            JOIN users u ON u.id = sar.user_id
            LEFT JOIN branches b ON b.id = sar.branch_id
            LEFT JOIN app_stats aps ON aps.user_id = u.id
            LEFT JOIN manual_offers mo ON mo.user_id = u.id
            LEFT JOIN assess_agg aa ON aa.user_id = u.id
            LEFT JOIN apt_agg apt ON apt.user_id = u.id
            WHERE sar.academic_year_id = %s
              AND u.role = 'student'
              AND COALESCE(u.is_active, TRUE) = TRUE
              AND sar.is_graduated = FALSE
            ORDER BY ranking_score DESC, sar.cgpa IS NULL ASC, sar.cgpa DESC, u.full_name ASC;
        """, (
            year["id"], year["id"], year["id"], year["id"],
            w_cgpa, w_skills, w_mock, w_lang, w_apt, w_offers, w_short, w_apps, w_cv,
            year["id"],
        ))
        rows = cur.fetchall()

    formatted = []
    for r in rows:
        formatted.append({
            "id": str(r["id"]),
            "full_name": r.get("full_name") or "",
            "email": r.get("email") or "",
            "department": r.get("department") or "",
            "branch_name": r.get("branch_name") or "",
            "study_year": r.get("study_year"),
            "is_dse": bool(r.get("is_dse")),
            "batch_year": r.get("batch_year"),
            "cgpa": float(r["cgpa"]) if r.get("cgpa") is not None else 0.0,
            "aggregate_pct": float(r["aggregate_pct"]) if r.get("aggregate_pct") is not None else None,
            "verified_skills_count": int(r.get("verified_skills_count") or 0),
            "verified_skills": parse_skills(r.get("verified_skills")),
            "college_verified": bool(r.get("college_verified")),
            "total_applications": int(r.get("total_applications") or 0),
            "offers_count": int(r.get("offers_count") or 0),
            "shortlisted_count": int(r.get("shortlisted_count") or 0),
            "rejected_count": int(r.get("rejected_count") or 0),
            "best_interview_pct": round(float(r.get("best_interview_pct") or 0.0), 2),
            "latest_lang_pct": round(float(r.get("latest_lang_pct") or 0.0), 2),
            "aptitude_avg_pct": round(float(r.get("aptitude_avg_pct") or 0.0), 2),
            "ranking_score": round(float(r.get("ranking_score") or 0.0), 2),
        })

    total = len(formatted)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    paged = formatted[start:start + page_size]

    return {
        "status": "success",
        "academic_year": year,
        "weights": policy.get("ranking_weights"),
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "podium": formatted[:3],
        "data": paged,
    }


@router.put("/students/{student_id}/verify")
def verify_student(student_id: str, req: VerifyStudentRequest):
    try:
        s_id = str(uuid.UUID(student_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid student_id format")

    with get_db() as cur:
        cur.execute("SELECT id, full_name, email, role FROM users WHERE id = %s;", (s_id,))
        student = cur.fetchone()
        if not student:
            raise HTTPException(status_code=404, detail="Student not found")
        if (student.get("role") or "").lower() != "student":
            raise HTTPException(status_code=400, detail="Selected user is not a student")

        cur.execute("""
            UPDATE users
            SET college_verified = %s
            WHERE id = %s;
        """, (req.college_verified, s_id))
        updated = {
            "id": student["id"],
            "full_name": student["full_name"],
            "email": student["email"],
            "college_verified": req.college_verified,
        }

    return {
        "status": "success",
        "data": {
            "id": str(updated["id"]),
            "full_name": updated["full_name"],
            "email": updated["email"],
            "college_verified": updated["college_verified"],
        }
    }


def _apply_student_as_admin(
    cur,
    student_id: str,
    internship: dict,
    policy: dict,
    admin_id: str,
    override: bool,
    override_reason: str | None,
    preloaded_assessment: dict | None = None,
) -> dict:
    year_id = str(internship["academic_year_id"])
    student_record = get_student_academic_record(cur, student_id, year_id, lock_for_update=True)
    offers_count = get_student_offers_count(cur, student_id, year_id)
    assessment_summary = preloaded_assessment if preloaded_assessment is not None else get_student_assessment_summary(cur, student_id, year_id)

    elig = evaluate_student_drive_eligibility(
        student_record=student_record,
        policy=policy,
        internship=internship,
        assessment_summary=assessment_summary,
        offers_count=offers_count,
        override=override,
    )
    if not elig["eligible"]:
        raise HTTPException(status_code=400, detail="; ".join(elig["reasons"]))

    if override and elig.get("override_applied") and not (override_reason and override_reason.strip()):
        raise HTTPException(status_code=400, detail="override_reason is required when bypassing drive eligibility criteria.")

    cur.execute("""
        SELECT id FROM applications
        WHERE user_id = %s AND internship_id = %s;
    """, (student_id, str(internship["id"])))
    if cur.fetchone():
        raise HTTPException(status_code=400, detail="This student has already applied to this internship.")

    snapshot = build_resume_snapshot(cur, student_id, student_record)
    new_id = str(uuid.uuid4())
    now = datetime.datetime.now(datetime.timezone.utc)
    now_naive = to_utc_naive(now)
    is_ovr = bool(elig.get("override_applied"))
    ovr_reason = (override_reason or "").strip() if is_ovr else None

    cur.execute("""
        INSERT INTO applications (
            id, user_id, internship_id, status, applied_at,
            is_admin_override, override_reason, applied_by_admin_id, resume_snapshot
        )
        VALUES (%s, %s, %s, 'Applied', %s, %s, %s, %s, %s);
    """, (
        new_id, student_id, str(internship["id"]), now_naive,
        is_ovr, ovr_reason, admin_id,
        json.dumps(snapshot, default=str),
    ))
    saved = {
        "id": new_id,
        "user_id": student_id,
        "internship_id": str(internship["id"]),
        "status": "Applied",
        "applied_at": now,
        "is_admin_override": is_ovr,
        "override_reason": ovr_reason,
    }

    if elig.get("override_applied"):
        log_audit(
            cur, year_id, "application", new_id, "ADMIN_OVERRIDE_APPLY",
            {"soft_reasons": elig.get("soft_reasons")},
            {"student_id": student_id, "internship_id": str(internship["id"])},
            admin_id,
            reason=(override_reason or "").strip(),
        )
    return dict(saved)


@router.post("/applications", status_code=status.HTTP_201_CREATED)
def admin_create_application(
    req: AdminCreateApplicationRequest,
    current_user: dict = Depends(require_admin),
):
    try:
        s_id = str(uuid.UUID(req.student_id))
        i_id = str(uuid.UUID(req.internship_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format for student_id or internship_id")

    with get_db() as cur:
        cur.execute("SELECT id, role FROM users WHERE id = %s;", (s_id,))
        student = cur.fetchone()
        if not student or (student.get("role") or "").lower() != "student":
            raise HTTPException(status_code=400, detail="Selected user is not a valid student")

        cur.execute("SELECT * FROM internships WHERE id = %s;", (i_id,))
        internship = cur.fetchone()
        if not internship:
            raise HTTPException(status_code=404, detail="Internship not found")

        year_id = str(internship["academic_year_id"]) if internship.get("academic_year_id") else resolve_academic_year(cur, None)["id"]
        internship_dict = dict(internship)
        internship_dict["academic_year_id"] = year_id
        policy = get_year_policy(cur, year_id)

        saved = _apply_student_as_admin(
            cur, s_id, internship_dict, policy, str(current_user["id"]), req.override, req.override_reason
        )

    return {
        "status": "success",
        "data": {
            "id": str(saved["id"]),
            "user_id": str(saved["user_id"]),
            "internship_id": str(saved["internship_id"]),
            "status": saved["status"],
            "is_admin_override": bool(saved.get("is_admin_override")),
            "override_reason": saved.get("override_reason") or "",
            "applied_at": saved["applied_at"].isoformat() if saved.get("applied_at") else None,
        }
    }


@router.post("/applications/bulk", status_code=status.HTTP_201_CREATED)
def admin_bulk_nominate(
    req: AdminBulkApplicationRequest,
    current_user: dict = Depends(require_admin),
):
    if not req.student_ids:
        raise HTTPException(status_code=400, detail="Select at least one student.")
    if len(req.student_ids) > 500:
        raise HTTPException(status_code=400, detail="Maximum 500 students per bulk nomination request.")
    try:
        i_id = str(uuid.UUID(req.internship_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid internship_id.")

    succeeded = 0
    skipped = []
    with get_db() as cur:
        cur.execute("SELECT * FROM internships WHERE id = %s;", (i_id,))
        internship = cur.fetchone()
        if not internship:
            raise HTTPException(status_code=404, detail="Internship not found")

        year_id = str(internship["academic_year_id"]) if internship.get("academic_year_id") else resolve_academic_year(cur, None)["id"]
        internship_dict = dict(internship)
        internship_dict["academic_year_id"] = year_id
        policy = get_year_policy(cur, year_id)
        cohort_assessments = get_cohort_assessment_summaries(cur, year_id)

        for sid in req.student_ids:
            try:
                s_uuid = str(uuid.UUID(sid))
                cur.execute("SAVEPOINT bulk_app;")
                _apply_student_as_admin(
                    cur, s_uuid, internship_dict, policy,
                    str(current_user["id"]), req.override, req.override_reason,
                    preloaded_assessment=cohort_assessments.get(s_uuid, {}),
                )
                cur.execute("RELEASE SAVEPOINT bulk_app;")
                succeeded += 1
            except HTTPException as he:
                cur.execute("ROLLBACK TO SAVEPOINT bulk_app;")
                skipped.append({"student_id": sid, "reason": he.detail})
            except ValueError:
                cur.execute("ROLLBACK TO SAVEPOINT bulk_app;")
                skipped.append({"student_id": sid, "reason": "Invalid student UUID"})

    return {
        "status": "success",
        "succeeded": succeeded,
        "skipped_count": len(skipped),
        "skipped": skipped,
    }


@router.get("/policies")
def get_policy(academic_year_id: str | None = Query(None)):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])
    return {"status": "success", "academic_year": year, "data": {
        "id": str(policy["id"]),
        "academic_year_id": str(policy["academic_year_id"]),
        "min_aggregate_pct": float(policy["min_aggregate_pct"]),
        "max_active_atkt": int(policy["max_active_atkt"]),
        "max_offers_per_student": int(policy["max_offers_per_student"]),
        "allow_higher_studies": bool(policy["allow_higher_studies"]),
        "allow_startup": bool(policy["allow_startup"]),
        "require_mock_interview_pass": bool(policy["require_mock_interview_pass"]),
        "min_mock_interview_pct": float(policy["min_mock_interview_pct"]),
        "require_language_test_pass": bool(policy["require_language_test_pass"]),
        "min_language_test_pct": float(policy["min_language_test_pct"]),
        "require_aptitude_pass": bool(policy["require_aptitude_pass"]),
        "min_aptitude_avg_pct": float(policy["min_aptitude_avg_pct"]),
        "waive_unscheduled_training_gate": bool(policy.get("waive_unscheduled_training_gate", True)),
        "aptitude_frequency": policy["aptitude_frequency"],
        "ranking_weights": policy["ranking_weights"],
    }}


@router.put("/policies")
def update_policy(req: UpdatePolicyRequest, current_user: dict = Depends(require_admin)):
    if req.aptitude_frequency not in ("Weekly", "Bi-weekly", "Monthly", "Custom"):
        raise HTTPException(status_code=400, detail="Invalid aptitude_frequency.")
    if req.max_offers_per_student < 1:
        raise HTTPException(status_code=400, detail="max_offers_per_student must be >= 1.")

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        old_policy = get_year_policy(cur, year["id"])
        weights = req.ranking_weights if req.ranking_weights is not None else old_policy["ranking_weights"]

        cur.execute("""
            UPDATE placement_policies
            SET min_aggregate_pct = %s,
                max_active_atkt = %s,
                max_offers_per_student = %s,
                allow_higher_studies = %s,
                allow_startup = %s,
                require_mock_interview_pass = %s,
                min_mock_interview_pct = %s,
                require_language_test_pass = %s,
                min_language_test_pct = %s,
                require_aptitude_pass = %s,
                min_aptitude_avg_pct = %s,
                waive_unscheduled_training_gate = %s,
                aptitude_frequency = %s,
                ranking_weights = %s
            WHERE academic_year_id = %s;
        """, (
            req.min_aggregate_pct, req.max_active_atkt, req.max_offers_per_student,
            req.allow_higher_studies, req.allow_startup,
            req.require_mock_interview_pass, req.min_mock_interview_pct,
            req.require_language_test_pass, req.min_language_test_pct,
            req.require_aptitude_pass, req.min_aptitude_avg_pct,
            req.waive_unscheduled_training_gate, req.aptitude_frequency,
            json.dumps(weights), year["id"],
        ))
        cur.execute("SELECT id FROM placement_policies WHERE academic_year_id = %s;", (year["id"],))
        updated = cur.fetchone()

        log_audit(
            cur, year["id"], "placement_policy", str(updated["id"]), "UPDATE_POLICY",
            {"min_aggregate_pct": float(old_policy["min_aggregate_pct"]), "max_offers_per_student": old_policy["max_offers_per_student"]},
            {"min_aggregate_pct": req.min_aggregate_pct, "max_offers_per_student": req.max_offers_per_student},
            str(current_user["id"]),
        )

    return {"status": "success", "message": "Placement policy updated."}


@router.post("/users/exam-section", status_code=status.HTTP_201_CREATED)
def provision_exam_section_user(
    req: CreateExamSectionUserRequest,
    current_user: dict = Depends(require_admin),
):
    email_clean = req.email.strip().lower()
    if not req.full_name or not req.full_name.strip():
        raise HTTPException(status_code=400, detail="Full name is required.")
    if not email_clean or "@" not in email_clean:
        raise HTTPException(status_code=400, detail="Valid email is required.")
    if not req.password or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    with get_db() as cur:
        cur.execute("SELECT id FROM users WHERE LOWER(email) = %s;", (email_clean,))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="An account with this email already exists.")

        new_id = str(uuid.uuid4())
        hashed = hash_password(req.password)
        cur.execute("""
            INSERT INTO users (id, full_name, email, password_hash, role, college_verified, skills, verified_skills)
            VALUES (%s, %s, %s, %s, 'exam_section', TRUE, %s, %s);
        """, (new_id, req.full_name.strip(), email_clean, hashed, to_json([]), to_json([])))
        created = {
            "id": new_id,
            "full_name": req.full_name.strip(),
            "email": email_clean,
            "role": "exam_section",
        }

        log_audit(
            cur, None, "user", new_id, "PROVISION_EXAM_SECTION",
            None, {"email": email_clean, "role": "exam_section"}, str(current_user["id"])
        )

    return {
        "status": "success",
        "data": {
            "id": str(created["id"]),
            "full_name": created["full_name"],
            "email": created["email"],
            "role": created["role"],
        }
    }


@router.put("/users/{user_id}/status")
def update_user_account_status(
    user_id: str,
    req: UpdateUserStatusRequest,
    current_user: dict = Depends(require_admin),
):
    try:
        u_id = str(uuid.UUID(user_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id.")
    if u_id == str(current_user["id"]):
        raise HTTPException(status_code=400, detail="You cannot deactivate your own admin account.")

    with get_db() as cur:
        cur.execute("SELECT id, full_name, email, role FROM users WHERE id = %s;", (u_id,))
        existing_u = cur.fetchone()
        if not existing_u:
            raise HTTPException(status_code=404, detail="User not found.")
        cur.execute("""
            UPDATE users
            SET is_active = %s,
                token_version = COALESCE(token_version, 1) + 1
            WHERE id = %s;
        """, (req.is_active, u_id))
        updated = existing_u

        log_audit(
            cur, None, "user", u_id, "USER_STATUS_UPDATE",
            None, {"is_active": req.is_active, "email": updated["email"]}, str(current_user["id"])
        )

    return {"status": "success", "message": f"Account {'activated' if req.is_active else 'deactivated'}."}


@router.post("/users/{user_id}/reset-password")
def admin_reset_user_password(
    user_id: str,
    req: AdminResetPasswordRequest,
    current_user: dict = Depends(require_admin),
):
    if not req.new_password or len(req.new_password) < 6:
        raise HTTPException(status_code=400, detail="Temporary password must be at least 6 characters.")
    try:
        u_id = str(uuid.UUID(user_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id.")

    new_hash = hash_password(req.new_password)
    with get_db() as cur:
        cur.execute("SELECT id, email FROM users WHERE id = %s;", (u_id,))
        updated = cur.fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="User not found.")
        cur.execute("""
            UPDATE users
            SET password_hash = %s,
                must_change_password = TRUE,
                token_version = COALESCE(token_version, 1) + 1
            WHERE id = %s;
        """, (new_hash, u_id))

        create_notification(
            cur, u_id,
            "Password Reset by Placement Officer",
            "An administrator reset your password. Please change your temporary password immediately after signing in.",
            "Security",
        )
        log_audit(
            cur, None, "user", u_id, "ADMIN_RESET_PASSWORD",
            None, {"email": updated["email"]}, str(current_user["id"])
        )

    return {"status": "success", "message": f"Temporary password set for {updated['email']} (must change on next login)."}


@router.get("/audit-logs")
def get_audit_logs(
    academic_year_id: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
):
    with get_db() as cur:
        if academic_year_id:
            cur.execute("""
                SELECT al.*, u.full_name AS actor_name, u.email AS actor_email
                FROM audit_logs al
                LEFT JOIN users u ON u.id = al.actor_id
                WHERE al.academic_year_id = %s OR al.academic_year_id IS NULL
                ORDER BY al.created_at DESC
                LIMIT %s;
            """, (academic_year_id, limit))
        else:
            cur.execute("""
                SELECT al.*, u.full_name AS actor_name, u.email AS actor_email
                FROM audit_logs al
                LEFT JOIN users u ON u.id = al.actor_id
                ORDER BY al.created_at DESC
                LIMIT %s;
            """, (limit,))
        rows = cur.fetchall()

    return {
        "status": "success",
        "data": [
            {
                "id": str(r["id"]),
                "entity_type": r["entity_type"],
                "entity_id": str(r["entity_id"]) if r.get("entity_id") else None,
                "action": r["action"],
                "old_values": parse_json_col(r.get("old_values")),
                "new_values": parse_json_col(r.get("new_values")),
                "actor_name": r.get("actor_name") or "System",
                "actor_email": r.get("actor_email") or "",
                "reason": r.get("reason") or "",
                "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            }
            for r in rows
        ],
    }
