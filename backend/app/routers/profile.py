import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.database import get_db, parse_skills, to_json, to_utc_naive
from app.auth import get_current_user, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    get_year_policy,
    get_student_academic_record,
    get_student_offers_count,
    get_student_assessment_summary,
    compute_auto_training_needs,
    validate_academic_marks_payload,
)

logger = logging.getLogger("placement-tracker.routers.profile")
router = APIRouter(prefix="/api/profile", tags=["profile"])


class UpdateProfileRequest(BaseModel):
    full_name: str | None = None
    branch_id: str | None = None
    study_year: int | None = None
    is_dse: bool | None = None
    batch_year: int | None = None
    roll_number: str | None = None
    tenth_pct: float | None = None
    twelfth_pct: float | None = None
    diploma_pct: float | None = None
    aggregate_pct: float | None = None
    cgpa: float | None = None
    active_atkt_count: int | None = None
    submit_for_verification: bool = False
    career_preference: str | None = None
    is_already_employed: bool | None = None
    consent_signed: bool | None = None
    english_gradation: str | None = None
    expected_companies: list[str] | None = None
    expected_locations: list[str] | None = None
    expected_package_lpa: float | None = None


def _build_eligibility_scorecard(record: dict | None, policy: dict, assessment_summary: dict, offers_count: int) -> dict:
    max_offers = int(policy.get("max_offers_per_student") or 2)
    if not record:
        return {
            "overall_ready": False,
            "offers_count": offers_count,
            "max_offers": max_offers,
            "gates": [],
        }

    min_agg = float(policy.get("min_aggregate_pct") or 60.0)
    max_atkt = int(policy.get("max_active_atkt") if policy.get("max_active_atkt") is not None else 0)
    agg = record.get("aggregate_pct")
    atkt = record.get("active_atkt_count")
    pref = record.get("career_preference") or "Placement"

    # Mock / remediation status
    mock_ok = True
    mock_detail = "Not required by policy"
    if policy.get("require_mock_interview_pass"):
        min_mock = float(policy.get("min_mock_interview_pct") or 60.0)
        m_cnt = assessment_summary.get("mock_count", 0)
        m_pct = assessment_summary.get("mock_pct")
        if m_cnt == 0:
            mock_ok = False
            mock_detail = "Pending Mock Interview"
        elif float(m_pct or 0) >= min_mock:
            mock_ok = True
            mock_detail = f"Passed ({m_pct}%)"
        else:
            waive = bool(policy.get("waive_unscheduled_training_gate", True)) and not assessment_summary.get("any_grooming_session_scheduled")
            g_ok = assessment_summary.get("grooming_completed") or waive
            p_ok = assessment_summary.get("post_training_after_completion") if assessment_summary.get("grooming_completed") else assessment_summary.get("post_training_passed")
            mock_ok = bool(g_ok and p_ok)
            mock_detail = "Qualified via Post-Training Test" if mock_ok else f"Failed ({m_pct}%) — Grooming + Re-test required"

    # Language & Aptitude status
    lang_ok = True
    lang_detail = "Passed"
    if policy.get("require_language_test_pass"):
        min_l = float(policy.get("min_language_test_pct") or 60.0)
        if assessment_summary.get("language_count", 0) == 0:
            lang_ok = False
            lang_detail = "Pending Language Test"
        elif float(assessment_summary.get("language_pct") or 0) < min_l:
            lang_ok = False
            lang_detail = f"{assessment_summary.get('language_pct')}% < {min_l}%"
        else:
            lang_detail = f"{assessment_summary.get('language_pct')}%"

    apt_ok = True
    apt_detail = "Passed"
    if policy.get("require_aptitude_pass"):
        min_a = float(policy.get("min_aptitude_avg_pct") or 60.0)
        if assessment_summary.get("aptitude_count", 0) == 0:
            apt_ok = False
            apt_detail = "No Aptitude Test recorded"
        elif float(assessment_summary.get("aptitude_avg") or 0) < min_a:
            apt_ok = False
            apt_detail = f"Avg {assessment_summary.get('aptitude_avg')}% < {min_a}%"
        else:
            apt_detail = f"Avg {assessment_summary.get('aptitude_avg')}%"

    marks_ok = record.get("verification_status") == "Verified" and bool(record.get("marks_locked"))
    agg_ok = agg is not None and float(agg) >= min_agg
    atkt_ok = atkt is not None and int(atkt) <= max_atkt
    consent_ok = bool(record.get("consent_signed")) and not bool(record.get("is_already_employed")) and pref != "Already Employed"
    offers_ok = offers_count < max_offers

    gates = [
        {"key": "exam_verified", "label": "Exam Section Verified", "passed": marks_ok, "detail": record.get("verification_status") or "Pending"},
        {"key": "aggregate", "label": f"Aggregate >= {min_agg:.0f}%", "passed": agg_ok, "detail": f"{agg}%" if agg is not None else "Not entered"},
        {"key": "atkt", "label": f"Active ATKTs <= {max_atkt}", "passed": atkt_ok, "detail": str(atkt) if atkt is not None else "Not entered"},
        {"key": "consent", "label": "Placement Consent & Track", "passed": consent_ok, "detail": pref if record.get("consent_signed") else "Consent unsigned"},
        {"key": "mock_interview", "label": "Mock Interview / Grooming", "passed": mock_ok, "detail": mock_detail},
        {"key": "language", "label": "Language & Soft-Skills", "passed": lang_ok, "detail": lang_detail},
        {"key": "aptitude", "label": "Aptitude Mock Average", "passed": apt_ok, "detail": apt_detail},
        {"key": "offers", "label": f"Offers Cap ({offers_count}/{max_offers})", "passed": offers_ok, "detail": f"{offers_count} / {max_offers} used"},
    ]
    return {
        "overall_ready": all(g["passed"] for g in gates),
        "offers_count": offers_count,
        "max_offers": max_offers,
        "gates": gates,
    }


def _has_active_application(cur, user_id: str, academic_year_id: str) -> bool:
    cur.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE a.user_id = %s
              AND i.academic_year_id = %s
              AND a.status IN ('Applied', 'Shortlisted', 'Offered')
        ) AS active;
    """, (str(user_id), str(academic_year_id)))
    return bool(cur.fetchone()["active"])


@router.get("/me")
def get_profile(current_user: dict = Depends(get_current_user)):
    with get_db() as cur:
        active_year = get_active_academic_year(cur)
        policy = get_year_policy(cur, active_year["id"])
        record = None
        offers_count = 0
        assessment_summary = {}
        training_needs = []
        has_active_apps = False
        has_resume = False

        if current_user.get("role") == "student":
            record = get_student_academic_record(cur, current_user["id"], active_year["id"])
            offers_count = get_student_offers_count(cur, current_user["id"], active_year["id"])
            assessment_summary = get_student_assessment_summary(cur, current_user["id"], active_year["id"])
            training_needs = compute_auto_training_needs(
                record, policy, assessment_summary, current_user.get("verified_skills")
            )
            has_active_apps = _has_active_application(cur, current_user["id"], active_year["id"])
            cur.execute("SELECT id FROM student_resumes WHERE user_id = %s;", (current_user["id"],))
            has_resume = bool(cur.fetchone())

    scorecard = _build_eligibility_scorecard(record, policy, assessment_summary, offers_count)

    # Clean numeric conversion for serialization
    rec_out = None
    if record:
        rec_out = {
            "id": record["id"],
            "academic_year_id": record["academic_year_id"],
            "branch_id": record.get("branch_id"),
            "branch_code": record.get("branch_code") or "",
            "branch_name": record.get("branch_name") or "",
            "study_year": record.get("study_year"),
            "is_dse": bool(record.get("is_dse")),
            "batch_year": record.get("batch_year"),
            "roll_number": record.get("roll_number") or "",
            "tenth_pct": float(record["tenth_pct"]) if record.get("tenth_pct") is not None else None,
            "twelfth_pct": float(record["twelfth_pct"]) if record.get("twelfth_pct") is not None else None,
            "diploma_pct": float(record["diploma_pct"]) if record.get("diploma_pct") is not None else None,
            "aggregate_pct": float(record["aggregate_pct"]) if record.get("aggregate_pct") is not None else None,
            "cgpa": float(record["cgpa"]) if record.get("cgpa") is not None else None,
            "active_atkt_count": record.get("active_atkt_count"),
            "verification_status": record.get("verification_status") or "Pending",
            "marks_locked": bool(record.get("marks_locked")),
            "exam_remark": record.get("exam_remark") or "",
            "verified_at": record["verified_at"].isoformat() if record.get("verified_at") else None,
            "career_preference": record.get("career_preference") or "Placement",
            "is_already_employed": bool(record.get("is_already_employed")),
            "consent_signed": bool(record.get("consent_signed")),
            "consent_signed_at": record["consent_signed_at"].isoformat() if record.get("consent_signed_at") else None,
            "english_gradation": record.get("english_gradation") or "",
            "expected_companies": record.get("expected_companies") or [],
            "expected_locations": record.get("expected_locations") or [],
            "expected_package_lpa": float(record["expected_package_lpa"]) if record.get("expected_package_lpa") is not None else None,
            "is_graduated": bool(record.get("is_graduated")),
        }

    return {
        "status": "success",
        "data": {
            "id": str(current_user["id"]),
            "full_name": current_user["full_name"],
            "email": current_user["email"],
            "role": current_user["role"],
            "skills": current_user.get("skills") or [],
            "verified_skills": current_user.get("verified_skills") or [],
            "batch_year": (rec_out.get("batch_year") if rec_out else None) or current_user.get("batch_year") or 0,
            "college_verified": bool(rec_out and rec_out.get("verification_status") == "Verified") or bool(current_user.get("college_verified")),
            "active_academic_year": active_year["label"],
            "academic_year_id": active_year["id"],
            "academic_record": rec_out,
            "eligibility_scorecard": scorecard,
            "assessment_summary": assessment_summary,
            "training_needs": training_needs,
            "consent_locked": has_active_apps,
            "has_resume_builder": has_resume,
        }
    }


@router.put("/me")
def update_my_profile(req: UpdateProfileRequest, current_user: dict = Depends(require_student)):
    valid_tracks = ("Placement", "Higher Studies", "Startup", "Already Employed")
    valid_eng = ("Excellent", "Good", "Average", "Poor")

    if req.career_preference is not None and req.career_preference not in valid_tracks:
        raise HTTPException(status_code=400, detail=f"career_preference must be one of: {', '.join(valid_tracks)}")
    if req.english_gradation is not None and req.english_gradation != "" and req.english_gradation not in valid_eng:
        raise HTTPException(status_code=400, detail=f"english_gradation must be one of: {', '.join(valid_eng)}")
    if req.study_year is not None and req.study_year not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="study_year must be 1, 2, 3, or 4.")
    if req.expected_package_lpa is not None and req.expected_package_lpa < 0:
        raise HTTPException(status_code=400, detail="expected_package_lpa cannot be negative.")

    with get_db() as cur:
        active_year = get_active_academic_year(cur)
        record = get_student_academic_record(cur, current_user["id"], active_year["id"], lock_for_update=True)

        if not record:
            cur.execute("""
                INSERT INTO student_academic_records (id, user_id, academic_year_id, study_year)
                VALUES (%s, %s, %s, 4);
            """, (str(uuid.uuid4()), current_user["id"], active_year["id"]))
            record = get_student_academic_record(cur, current_user["id"], active_year["id"], lock_for_update=True)

        marks_locked = bool(record.get("marks_locked"))
        has_active_apps = _has_active_application(cur, current_user["id"], active_year["id"])

        # Check if student is attempting to edit locked academic fields
        academic_fields_touched = any(
            v is not None for v in (
                req.branch_id, req.study_year, req.is_dse, req.batch_year, req.roll_number,
                req.tenth_pct, req.twelfth_pct, req.diploma_pct, req.aggregate_pct,
                req.cgpa, req.active_atkt_count,
            )
        )
        if marks_locked and academic_fields_touched:
            raise HTTPException(
                status_code=400,
                detail="Academic marks are verified & locked by Exam Section. Request Exam Section to unlock before editing."
            )

        # Loophole 1.3: Lock consent_signed, career_preference, is_already_employed, english_gradation once active apps exist
        if has_active_apps:
            if req.consent_signed is False and record.get("consent_signed"):
                raise HTTPException(
                    status_code=400,
                    detail="Consent cannot be revoked while you have active applications. Contact Placement Admin."
                )
            if req.career_preference is not None and req.career_preference != (record.get("career_preference") or "Placement"):
                raise HTTPException(
                    status_code=400,
                    detail="Career preference is locked while you have active applications. Request Admin or Exam Section to update it."
                )
            if req.is_already_employed is not None and req.is_already_employed != bool(record.get("is_already_employed")):
                raise HTTPException(
                    status_code=400,
                    detail="Employment status is locked while you have active applications. Request Admin or Exam Section to update it."
                )
            if req.english_gradation is not None and req.english_gradation != (record.get("english_gradation") or ""):
                raise HTTPException(
                    status_code=400,
                    detail="English self-gradation is locked while you have active applications."
                )

        # Resolve academic field updates
        if marks_locked:
            branch_id = record.get("branch_id")
            study_year = record.get("study_year")
            is_dse = bool(record.get("is_dse"))
            batch_year = record.get("batch_year")
            roll_number = record.get("roll_number")
            tenth_pct = record.get("tenth_pct")
            clean_twelfth = record.get("twelfth_pct")
            clean_diploma = record.get("diploma_pct")
            aggregate_pct = record.get("aggregate_pct")
            cgpa = record.get("cgpa")
            active_atkt = record.get("active_atkt_count")
            ver_status = record.get("verification_status")
        else:
            branch_id = record.get("branch_id")
            if req.branch_id:
                try:
                    b_uuid = str(uuid.UUID(req.branch_id))
                except ValueError:
                    raise HTTPException(status_code=400, detail="Invalid branch_id.")
                cur.execute("SELECT id FROM branches WHERE id = %s AND is_active = TRUE;", (b_uuid,))
                if not cur.fetchone():
                    raise HTTPException(status_code=400, detail="Selected branch does not exist or is inactive.")
                branch_id = b_uuid

            study_year = req.study_year if req.study_year is not None else record.get("study_year")
            is_dse = req.is_dse if req.is_dse is not None else bool(record.get("is_dse"))
            batch_year = req.batch_year if req.batch_year is not None else record.get("batch_year")
            roll_number = req.roll_number.strip() if req.roll_number is not None else record.get("roll_number")
            tenth_pct = req.tenth_pct if req.tenth_pct is not None else record.get("tenth_pct")
            twelfth_pct = req.twelfth_pct if req.twelfth_pct is not None else record.get("twelfth_pct")
            diploma_pct = req.diploma_pct if req.diploma_pct is not None else record.get("diploma_pct")
            aggregate_pct = req.aggregate_pct if req.aggregate_pct is not None else record.get("aggregate_pct")
            cgpa = req.cgpa if req.cgpa is not None else record.get("cgpa")
            active_atkt = req.active_atkt_count if req.active_atkt_count is not None else record.get("active_atkt_count")

            clean_twelfth, clean_diploma = validate_academic_marks_payload(
                is_dse=is_dse,
                tenth_pct=float(tenth_pct) if tenth_pct is not None else None,
                twelfth_pct=float(twelfth_pct) if twelfth_pct is not None else None,
                diploma_pct=float(diploma_pct) if diploma_pct is not None else None,
                aggregate_pct=float(aggregate_pct) if aggregate_pct is not None else None,
                cgpa=float(cgpa) if cgpa is not None else None,
                active_atkt_count=int(active_atkt) if active_atkt is not None else None,
                require_complete=bool(req.submit_for_verification),
            )
            # If rejected earlier and student updates marks, reset to Pending
            ver_status = "Pending" if (record.get("verification_status") == "Rejected" and academic_fields_touched) else record.get("verification_status", "Pending")

        career_pref = req.career_preference if req.career_preference is not None else (record.get("career_preference") or "Placement")
        is_emp = req.is_already_employed if req.is_already_employed is not None else bool(record.get("is_already_employed"))
        if career_pref == "Already Employed":
            is_emp = True
        elif req.is_already_employed is True:
            career_pref = "Already Employed"

        consent_signed = req.consent_signed if req.consent_signed is not None else bool(record.get("consent_signed"))
        consent_at = record.get("consent_signed_at")
        if consent_signed and not record.get("consent_signed"):
            consent_at = datetime.datetime.now(datetime.timezone.utc)
        elif not consent_signed:
            consent_at = None

        eng_grad = req.english_gradation if (req.english_gradation is not None and req.english_gradation != "") else record.get("english_gradation")
        exp_companies = [c.strip() for c in req.expected_companies if c and c.strip()] if req.expected_companies is not None else (record.get("expected_companies") or [])
        exp_locations = [l.strip() for l in req.expected_locations if l and l.strip()] if req.expected_locations is not None else (record.get("expected_locations") or [])
        exp_pkg = req.expected_package_lpa if req.expected_package_lpa is not None else record.get("expected_package_lpa")

        cur.execute("""
            UPDATE student_academic_records
            SET branch_id = %s,
                study_year = %s,
                is_dse = %s,
                batch_year = %s,
                roll_number = %s,
                tenth_pct = %s,
                twelfth_pct = %s,
                diploma_pct = %s,
                aggregate_pct = %s,
                cgpa = %s,
                active_atkt_count = %s,
                verification_status = %s,
                career_preference = %s,
                is_already_employed = %s,
                consent_signed = %s,
                consent_signed_at = %s,
                english_gradation = %s,
                expected_companies = %s,
                expected_locations = %s,
                expected_package_lpa = %s,
                updated_at = NOW()
            WHERE id = %s;
        """, (
            branch_id, study_year, is_dse, batch_year, roll_number,
            tenth_pct, clean_twelfth, clean_diploma, aggregate_pct, cgpa, active_atkt,
            ver_status, career_pref, is_emp, consent_signed, to_utc_naive(consent_at),
            eng_grad, to_json(exp_companies), to_json(exp_locations), exp_pkg, record["id"]
        ))

        if req.full_name and req.full_name.strip():
            cur.execute("UPDATE users SET full_name = %s WHERE id = %s;", (req.full_name.strip(), current_user["id"]))

        if not marks_locked:
            b_code = None
            if branch_id:
                cur.execute("SELECT code FROM branches WHERE id = %s;", (branch_id,))
                br = cur.fetchone()
                if br:
                    b_code = br["code"]
            cur.execute("""
                UPDATE users
                SET batch_year = COALESCE(%s, batch_year),
                    department = COALESCE(%s, department),
                    cgpa = %s
                WHERE id = %s;
            """, (batch_year, b_code, cgpa, current_user["id"]))

    return {"status": "success", "message": "Profile updated successfully."}
