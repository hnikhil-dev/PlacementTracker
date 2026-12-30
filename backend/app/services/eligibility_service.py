import json
import uuid
import logging
from typing import Any
from fastapi import HTTPException
from app.database import parse_skills, parse_int_list, parse_json_col

logger = logging.getLogger("placement-tracker.eligibility")


def log_audit(
    cur,
    academic_year_id: str | None,
    entity_type: str,
    entity_id: str | None,
    action: str,
    old_values: dict | None,
    new_values: dict | None,
    actor_id: str | None,
    reason: str | None = None,
):
    """Append an immutable audit log entry inside the active DB transaction."""
    cur.execute("""
        INSERT INTO audit_logs (
            id, academic_year_id, entity_type, entity_id, action,
            old_values, new_values, actor_id, reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
    """, (
        str(uuid.uuid4()),
        academic_year_id,
        entity_type,
        entity_id,
        action,
        json.dumps(old_values, default=str) if old_values is not None else None,
        json.dumps(new_values, default=str) if new_values is not None else None,
        actor_id,
        reason,
    ))


def create_notification(cur, user_id: str, title: str, message: str, category: str = "General"):
    """Insert an in-app notification for a student inside the active DB transaction."""
    cur.execute("""
        INSERT INTO notifications (id, user_id, title, message, category)
        VALUES (%s, %s, %s, %s, %s);
    """, (str(uuid.uuid4()), str(user_id), title[:180], message, category[:40]))


def get_active_academic_year(cur) -> dict:
    cur.execute("""
        SELECT id, label, start_date, end_date, is_active, created_at
        FROM academic_years
        WHERE is_active = TRUE
        LIMIT 1;
    """)
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=500, detail="No active academic year configured.")
    row["id"] = str(row["id"])
    return dict(row)


def resolve_academic_year(cur, academic_year_id: str | None = None) -> dict:
    if not academic_year_id:
        return get_active_academic_year(cur)
    cur.execute("""
        SELECT id, label, start_date, end_date, is_active, created_at
        FROM academic_years
        WHERE id = %s;
    """, (str(academic_year_id),))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Academic year not found.")
    row["id"] = str(row["id"])
    return dict(row)


def get_year_policy(cur, academic_year_id: str) -> dict:
    cur.execute("""
        SELECT * FROM placement_policies
        WHERE academic_year_id = %s;
    """, (str(academic_year_id),))
    policy = cur.fetchone()
    if not policy:
        cur.execute("""
            INSERT IGNORE INTO placement_policies (id, academic_year_id)
            VALUES (%s, %s);
        """, (str(uuid.uuid4()), str(academic_year_id)))
        cur.execute("SELECT * FROM placement_policies WHERE academic_year_id = %s;", (str(academic_year_id),))
        policy = cur.fetchone()
    res = dict(policy)
    res["ranking_weights"] = parse_json_col(res.get("ranking_weights"), {})
    return res


def get_student_academic_record(cur, user_id: str, academic_year_id: str, lock_for_update: bool = False) -> dict | None:
    lock_clause = "FOR UPDATE" if lock_for_update else ""
    cur.execute(f"""
        SELECT sar.*,
               b.code AS branch_code,
               b.name AS branch_name
        FROM student_academic_records sar
        LEFT JOIN branches b ON b.id = sar.branch_id
        WHERE sar.user_id = %s AND sar.academic_year_id = %s
        {lock_clause};
    """, (str(user_id), str(academic_year_id)))
    row = cur.fetchone()
    if not row:
        return None
    rec = dict(row)
    rec["id"] = str(rec["id"])
    rec["user_id"] = str(rec["user_id"])
    rec["academic_year_id"] = str(rec["academic_year_id"])
    if rec.get("branch_id"):
        rec["branch_id"] = str(rec["branch_id"])
    rec["expected_companies"] = parse_skills(rec.get("expected_companies"))
    rec["expected_locations"] = parse_skills(rec.get("expected_locations"))
    return rec


def get_student_offers_count(cur, user_id: str, academic_year_id: str) -> int:
    cur.execute("""
        SELECT COUNT(*) + (
            SELECT COUNT(*) FROM placement_records
            WHERE user_id = %s AND academic_year_id = %s AND application_id IS NULL
              AND status IN ('Offered','Accepted','Joined')
        ) AS cnt
        FROM applications a
        JOIN internships i ON i.id = a.internship_id
        WHERE a.user_id = %s
          AND i.academic_year_id = %s
          AND a.status = 'Offered';
    """, (str(user_id), str(academic_year_id), str(user_id), str(academic_year_id)))
    return int(cur.fetchone()["cnt"] or 0)


def get_cohort_assessment_summaries(cur, academic_year_id: str, user_id: str | None = None) -> dict[str, dict]:
    """
    Single SQL CTE query aggregating assessment records and Interview & Grooming
    training completion per student for a given academic year (Loophole 4.2).
    """
    user_filter = "AND ar.user_id = %s" if user_id else ""
    params_base = [str(academic_year_id)] + ([str(user_id)] if user_id else [])

    # Check if any Interview & Grooming session has been scheduled in this academic year
    cur.execute("""
        SELECT EXISTS (
            SELECT 1 FROM training_sessions
            WHERE academic_year_id = %s
              AND category = 'Interview & Grooming'
              AND status <> 'Cancelled'
        ) AS has_grooming_session;
    """, (str(academic_year_id),))
    any_grooming_session = bool(cur.fetchone()["has_grooming_session"])

    # Fetch qualifying_pct for Post-Training Interview Test
    cur.execute("""
        SELECT assessment_type, qualifying_pct
        FROM assessment_rubrics
        WHERE academic_year_id = %s;
    """, (str(academic_year_id),))
    rubrics = {r["assessment_type"]: float(r["qualifying_pct"]) for r in cur.fetchall()}
    post_training_qualifying = rubrics.get("Post-Training Interview Test", 60.0)

    # Single-pass CTE aggregating all assessment counts & latest scores without correlated subqueries
    cur.execute(f"""
        WITH ranked AS (
            SELECT
                ar.user_id,
                ar.assessment_type,
                ar.percentage,
                ar.passed,
                ar.parameter_scores,
                ar.rubric_snapshot,
                ar.conducted_on,
                ar.created_at,
                ROW_NUMBER() OVER (
                    PARTITION BY ar.user_id, ar.assessment_type
                    ORDER BY ar.conducted_on DESC, ar.created_at DESC
                ) AS rn
            FROM assessment_records ar
            WHERE ar.academic_year_id = %s
            {user_filter}
        ),
        type_counts AS (
            SELECT
                ar.user_id,
                COUNT(CASE WHEN ar.assessment_type = 'Mock Interview' THEN 1 END) AS mock_count,
                COUNT(CASE WHEN ar.assessment_type = 'Language & Soft-Skills' THEN 1 END) AS language_count,
                COUNT(CASE WHEN ar.assessment_type = 'Aptitude Mock Test' THEN 1 END) AS aptitude_count,
                COALESCE(ROUND(AVG(CASE WHEN ar.assessment_type = 'Aptitude Mock Test' THEN ar.percentage END), 2), 0) AS aptitude_avg
            FROM assessment_records ar
            WHERE ar.academic_year_id = %s
            {user_filter}
            GROUP BY ar.user_id
        ),
        grooming_comp AS (
            SELECT
                te.user_id,
                MAX(te.updated_at) AS completed_at
            FROM training_enrollments te
            JOIN training_sessions ts ON ts.id = te.session_id
            WHERE ts.academic_year_id = %s
              AND ts.category = 'Interview & Grooming'
              AND te.attendance_status = 'Completed'
            GROUP BY te.user_id
        )
        SELECT
            u.id AS user_id,
            mock.percentage AS mock_pct,
            mock.passed AS mock_passed,
            mock.parameter_scores AS mock_params,
            mock.rubric_snapshot AS mock_rubric,
            COALESCE(tc.mock_count, 0) AS mock_count,
            post.percentage AS post_training_pct,
            post.passed AS post_training_passed,
            post.created_at AS post_training_at,
            lang.percentage AS language_pct,
            lang.passed AS language_passed,
            COALESCE(tc.language_count, 0) AS language_count,
            COALESCE(tc.aptitude_avg, 0) AS aptitude_avg,
            COALESCE(tc.aptitude_count, 0) AS aptitude_count,
            gc.completed_at AS grooming_completed_at
        FROM users u
        LEFT JOIN ranked mock ON mock.user_id = u.id AND mock.assessment_type = 'Mock Interview' AND mock.rn = 1
        LEFT JOIN ranked post ON post.user_id = u.id AND post.assessment_type = 'Post-Training Interview Test' AND post.rn = 1
        LEFT JOIN ranked lang ON lang.user_id = u.id AND lang.assessment_type = 'Language & Soft-Skills' AND lang.rn = 1
        LEFT JOIN type_counts tc ON tc.user_id = u.id
        LEFT JOIN grooming_comp gc ON gc.user_id = u.id
        WHERE u.role = 'student'
        {"AND u.id = %s" if user_id else ""};
    """, tuple(
        params_base
        + params_base
        + [str(academic_year_id)]
        + ([str(user_id)] if user_id else [])
    ))

    summaries: dict[str, dict] = {}
    for row in cur.fetchall():
        uid = str(row["user_id"])
        mock_pct = float(row["mock_pct"]) if row["mock_pct"] is not None else None
        post_pct = float(row["post_training_pct"]) if row["post_training_pct"] is not None else None
        lang_pct = float(row["language_pct"]) if row["language_pct"] is not None else None
        apt_avg = float(row["aptitude_avg"] or 0.0)
        best_interview = max(mock_pct or 0.0, post_pct or 0.0)

        grooming_completed = row["grooming_completed_at"] is not None
        post_after_training = False
        if post_pct is not None and post_pct >= post_training_qualifying:
            if grooming_completed and row["post_training_at"] and row["grooming_completed_at"]:
                post_after_training = row["post_training_at"] >= row["grooming_completed_at"]
            elif grooming_completed:
                post_after_training = True

        # Check grooming rubric sub-score (< 60% of grooming max_marks)
        low_grooming_subscore = False
        mock_params = parse_json_col(row.get("mock_params"), {})
        mock_rubric = parse_json_col(row.get("mock_rubric"), [])
        if isinstance(mock_params, dict) and "grooming" in mock_params:
            g_max = 25.0
            if isinstance(mock_rubric, list):
                for item in mock_rubric:
                    if isinstance(item, dict) and item.get("key") == "grooming":
                        g_max = float(item.get("max_marks") or 25.0)
                        break
            if g_max > 0 and (float(mock_params.get("grooming") or 0) / g_max) * 100.0 < 60.0:
                low_grooming_subscore = True

        summaries[uid] = {
            "mock_pct": mock_pct,
            "mock_passed": bool(row["mock_passed"]) if row["mock_passed"] is not None else False,
            "mock_count": int(row["mock_count"] or 0),
            "post_training_pct": post_pct,
            "post_training_passed": bool(post_pct is not None and post_pct >= post_training_qualifying),
            "post_training_after_completion": post_after_training,
            "post_training_qualifying_pct": post_training_qualifying,
            "best_interview_pct": best_interview,
            "language_pct": lang_pct,
            "language_count": int(row["language_count"] or 0),
            "aptitude_avg": apt_avg,
            "aptitude_count": int(row["aptitude_count"] or 0),
            "grooming_completed": grooming_completed,
            "any_grooming_session_scheduled": any_grooming_session,
            "low_grooming_subscore": low_grooming_subscore,
        }
    return summaries


def get_student_assessment_summary(cur, user_id: str, academic_year_id: str) -> dict:
    summaries = get_cohort_assessment_summaries(cur, academic_year_id, user_id=str(user_id))
    return summaries.get(str(user_id), {
        "mock_pct": None,
        "mock_passed": False,
        "mock_count": 0,
        "post_training_pct": None,
        "post_training_passed": False,
        "post_training_after_completion": False,
        "post_training_qualifying_pct": 60.0,
        "best_interview_pct": 0.0,
        "language_pct": None,
        "language_count": 0,
        "aptitude_avg": 0.0,
        "aptitude_count": 0,
        "grooming_completed": False,
        "any_grooming_session_scheduled": False,
        "low_grooming_subscore": False,
    })


def compute_auto_training_needs(
    student_record: dict | None,
    policy: dict,
    assessment_summary: dict,
    verified_skills: list[str] | None = None,
    drive_required_skills: list[str] | None = None,
) -> list[dict]:
    """Compute auto-identified training needs per Section 4.3."""
    needs = []
    if not student_record:
        return needs

    eng = (student_record.get("english_gradation") or "").strip()
    lang_pct = assessment_summary.get("language_pct")
    lang_count = assessment_summary.get("language_count", 0)
    min_lang = float(policy.get("min_language_test_pct") or 60.0)

    if eng in ("Average", "Poor") or (lang_count > 0 and (lang_pct or 0.0) < min_lang):
        reasons = []
        if eng in ("Average", "Poor"):
            reasons.append(f"English gradation: {eng}")
        if lang_count > 0 and (lang_pct or 0.0) < min_lang:
            reasons.append(f"Language score {lang_pct}% < {min_lang}%")
        needs.append({
            "category": "English & Soft-Skills",
            "reason": "; ".join(reasons),
        })

    mock_count = assessment_summary.get("mock_count", 0)
    mock_pct = assessment_summary.get("mock_pct")
    min_mock = float(policy.get("min_mock_interview_pct") or 60.0)
    post_ok = assessment_summary.get("post_training_after_completion", False)
    if (mock_count > 0 and (mock_pct or 0.0) < min_mock and not post_ok) or assessment_summary.get("low_grooming_subscore"):
        reasons = []
        if mock_count > 0 and (mock_pct or 0.0) < min_mock:
            reasons.append(f"Mock Interview {mock_pct}% < {min_mock}%")
        if assessment_summary.get("low_grooming_subscore"):
            reasons.append("Grooming & Presentation rubric < 60%")
        needs.append({
            "category": "Interview & Grooming",
            "reason": "; ".join(reasons),
        })

    apt_count = assessment_summary.get("aptitude_count", 0)
    apt_avg = assessment_summary.get("aptitude_avg", 0.0)
    min_apt = float(policy.get("min_aptitude_avg_pct") or 60.0)
    if apt_count > 0 and apt_avg < min_apt:
        needs.append({
            "category": "Aptitude",
            "reason": f"Aptitude average {apt_avg}% < {min_apt}%",
        })

    if drive_required_skills:
        v_set = {s.strip().lower() for s in (verified_skills or []) if s.strip()}
        missing = [s for s in drive_required_skills if s.strip().lower() not in v_set]
        if missing:
            needs.append({
                "category": "Technical",
                "reason": f"Missing verified skills: {', '.join(missing[:5])}",
                "missing_skills": missing,
            })

    return needs


def validate_academic_marks_payload(
    is_dse: bool,
    tenth_pct: float | None,
    twelfth_pct: float | None,
    diploma_pct: float | None,
    aggregate_pct: float | None,
    cgpa: float | None,
    active_atkt_count: int | None,
    require_complete: bool = False,
) -> tuple[float | None, float | None]:
    """
    Validate marks & enforce DSE conditional rules (Loopholes 2.2 & 2.7):
    - Regular (is_dse=False): uses twelfth_pct, clears diploma_pct to None.
    - DSE (is_dse=True): uses diploma_pct, clears twelfth_pct to None.
    """
    for label, val in (
        ("10th %", tenth_pct),
        ("12th %", twelfth_pct),
        ("Diploma %", diploma_pct),
        ("Aggregate %", aggregate_pct),
    ):
        if val is not None and (val < 0 or val > 100):
            raise HTTPException(status_code=400, detail=f"{label} must be between 0 and 100.")

    if cgpa is not None and (cgpa < 0 or cgpa > 10):
        raise HTTPException(status_code=400, detail="CGPA must be between 0 and 10.")

    if active_atkt_count is not None and active_atkt_count < 0:
        raise HTTPException(status_code=400, detail="Active ATKT count cannot be negative.")

    if is_dse:
        clean_twelfth = None
        clean_diploma = diploma_pct
    else:
        clean_twelfth = twelfth_pct
        clean_diploma = None

    if require_complete:
        missing = []
        if tenth_pct is None:
            missing.append("10th %")
        if is_dse and clean_diploma is None:
            missing.append("Diploma %")
        if not is_dse and clean_twelfth is None:
            missing.append("12th %")
        if aggregate_pct is None:
            missing.append("Aggregate %")
        if active_atkt_count is None:
            missing.append("Active ATKT count")
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Required academic fields missing: {', '.join(missing)}",
            )

    return clean_twelfth, clean_diploma


def evaluate_student_drive_eligibility(
    student_record: dict | None,
    policy: dict,
    internship: dict,
    assessment_summary: dict,
    offers_count: int,
    override: bool = False,
) -> dict[str, Any]:
    """
    Shared two-layer eligibility evaluator (PRD Section 4.1 + Loopholes 1.2, 2.3, 2.4, 2.6, 2.7):
    - Layer 1 (Hard Gates): NEVER bypassed, even when override=True.
    - Layer 2 (Drive/Policy Criteria): Bypassed only when override=True (Admin manual override).
    """
    hard_reasons: list[str] = []
    soft_reasons: list[str] = []

    if not student_record:
        return {
            "eligible": False,
            "hard_blocked": True,
            "reasons": ["No academic record enrolled for this academic year."],
            "hard_reasons": ["No academic record enrolled for this academic year."],
            "soft_reasons": [],
            "offers_count": offers_count,
            "max_offers": int(policy.get("max_offers_per_student") or 2),
        }

    max_offers = int(policy.get("max_offers_per_student") or 2)

    # ── LAYER 1: NON-OVERRIDABLE HARD GATES ────────────────────────────────
    if student_record.get("is_graduated"):
        hard_reasons.append("Student cohort is marked as Graduated / Archived.")

    if (student_record.get("verification_status") != "Verified") or (not student_record.get("marks_locked")):
        status_label = student_record.get("verification_status") or "Pending"
        hard_reasons.append(f"Marks pending Exam Section verification (status: {status_label}).")

    if not student_record.get("consent_signed"):
        hard_reasons.append("Placement consent is not signed in Profile.")

    pref = (student_record.get("career_preference") or "Placement").strip()
    if student_record.get("is_already_employed") or pref == "Already Employed":
        hard_reasons.append("Student is marked as Already Employed.")

    if offers_count >= max_offers:
        hard_reasons.append(f"Maximum {max_offers}-offer limit reached ({offers_count}/{max_offers}).")

    # ── LAYER 2: OVERRIDABLE POLICY & DRIVE CRITERIA ───────────────────────
    # 1. Career Track check (drive override takes precedence if non-null; Loophole 2.6)
    if pref == "Higher Studies":
        allow_hs = internship.get("allow_higher_studies_override")
        if allow_hs is None:
            allow_hs = bool(policy.get("allow_higher_studies"))
        if not allow_hs:
            soft_reasons.append("Higher Studies track is excluded by placement policy/drive.")
    elif pref == "Startup":
        allow_st = internship.get("allow_startup_override")
        if allow_st is None:
            allow_st = bool(policy.get("allow_startup"))
        if not allow_st:
            soft_reasons.append("Startup track is excluded by placement policy/drive.")

    # 2. Academic Cutoffs (Global Policy sets the floor; drive can only tighten; Loophole 2.6)
    global_min_agg = float(policy.get("min_aggregate_pct") or 60.0)
    drive_min_agg = float(internship.get("min_aggregate_pct") if internship.get("min_aggregate_pct") is not None else global_min_agg)
    effective_min_agg = max(global_min_agg, drive_min_agg)

    agg = student_record.get("aggregate_pct")
    if agg is None:
        soft_reasons.append("Aggregate percentage is not entered.")
    elif float(agg) < effective_min_agg:
        soft_reasons.append(f"Aggregate {float(agg):.2f}% is below required {effective_min_agg:.2f}%.")

    global_max_atkt = int(policy.get("max_active_atkt") if policy.get("max_active_atkt") is not None else 0)
    drive_max_atkt = int(internship.get("max_active_atkt") if internship.get("max_active_atkt") is not None else global_max_atkt)
    effective_max_atkt = min(global_max_atkt, drive_max_atkt)

    atkt = student_record.get("active_atkt_count")
    if atkt is None:
        soft_reasons.append("Active ATKT count is not entered.")
    elif int(atkt) > effective_max_atkt:
        soft_reasons.append(f"Active ATKTs ({int(atkt)}) exceed maximum allowed ({effective_max_atkt}).")

    min_10th = internship.get("min_tenth_pct")
    if min_10th is not None:
        tenth = student_record.get("tenth_pct")
        if tenth is None or float(tenth) < float(min_10th):
            soft_reasons.append(f"10th % ({tenth if tenth is not None else 'N/A'}) is below {float(min_10th):.2f}%.")

    min_12_dip = internship.get("min_twelfth_or_diploma_pct")
    if min_12_dip is not None:
        is_dse = bool(student_record.get("is_dse"))
        val = student_record.get("diploma_pct") if is_dse else student_record.get("twelfth_pct")
        label = "Diploma %" if is_dse else "12th %"
        if val is None or float(val) < float(min_12_dip):
            soft_reasons.append(f"{label} ({val if val is not None else 'N/A'}) is below {float(min_12_dip):.2f}%.")

    # 3. Branch, Study Year, DSE, Batch Year filters
    allowed_branches = [b.lower() for b in parse_skills(internship.get("allowed_branches"))]
    if allowed_branches:
        b_code = (student_record.get("branch_code") or "").lower()
        b_name = (student_record.get("branch_name") or "").lower()
        if b_code not in allowed_branches and b_name not in allowed_branches:
            soft_reasons.append(f"Branch ({student_record.get('branch_code') or 'Unassigned'}) is not in allowed branches.")

    allowed_years = parse_int_list(internship.get("allowed_study_years"))
    if allowed_years and int(student_record.get("study_year") or 0) not in allowed_years:
        soft_reasons.append(f"Study year ({student_record.get('study_year')}) not eligible for this drive.")

    if internship.get("allow_dse") in (False, 0) and student_record.get("is_dse"):
        soft_reasons.append("Direct Second Year (DSE) students are excluded from this drive.")

    allowed_batches = parse_int_list(internship.get("allowed_batch_years"))
    if allowed_batches and int(student_record.get("batch_year") or 0) not in allowed_batches:
        soft_reasons.append(f"Passing batch ({student_record.get('batch_year') or 'N/A'}) not eligible for this drive.")

    # 4. Assessment & Remediation Gates (Loopholes 2.3 & 2.4)
    if policy.get("require_mock_interview_pass"):
        min_mock = float(policy.get("min_mock_interview_pct") or 60.0)
        mock_count = assessment_summary.get("mock_count", 0)
        mock_pct = assessment_summary.get("mock_pct")
        if mock_count == 0:
            soft_reasons.append("No Mock Interview assessment recorded.")
        elif float(mock_pct or 0.0) < min_mock:
            # Must complete Interview & Grooming training (unless waived when unscheduled) AND pass Post-Training Interview Test
            waive_training = bool(policy.get("waive_unscheduled_training_gate", True)) and not assessment_summary.get("any_grooming_session_scheduled")
            grooming_ok = assessment_summary.get("grooming_completed") or waive_training
            post_ok = (
                assessment_summary.get("post_training_after_completion")
                if assessment_summary.get("grooming_completed")
                else assessment_summary.get("post_training_passed")
            )
            if not (grooming_ok and post_ok):
                if not grooming_ok:
                    soft_reasons.append(f"Mock Interview ({mock_pct}%) below {min_mock}% — complete Interview & Grooming training and pass Post-Training Interview Test.")
                else:
                    q_pct = assessment_summary.get("post_training_qualifying_pct", 60.0)
                    soft_reasons.append(f"Post-Training Interview Test score must be >= {q_pct}% after training completion.")

    if policy.get("require_language_test_pass"):
        min_lang = float(policy.get("min_language_test_pct") or 60.0)
        if assessment_summary.get("language_count", 0) == 0:
            soft_reasons.append("No Language & Soft-Skills test recorded.")
        elif float(assessment_summary.get("language_pct") or 0.0) < min_lang:
            soft_reasons.append(f"Language & Soft-Skills score ({assessment_summary.get('language_pct')}%) is below {min_lang}%.")

    if policy.get("require_aptitude_pass"):
        min_apt = float(policy.get("min_aptitude_avg_pct") or 60.0)
        if assessment_summary.get("aptitude_count", 0) == 0:
            soft_reasons.append("No Aptitude Mock Test recorded.")
        elif float(assessment_summary.get("aptitude_avg") or 0.0) < min_apt:
            soft_reasons.append(f"Aptitude average ({assessment_summary.get('aptitude_avg')}%) is below {min_apt}%.")

    effective_reasons = list(hard_reasons) if override else (hard_reasons + soft_reasons)
    return {
        "eligible": len(effective_reasons) == 0,
        "hard_blocked": len(hard_reasons) > 0,
        "reasons": effective_reasons,
        "hard_reasons": hard_reasons,
        "soft_reasons": soft_reasons,
        "offers_count": offers_count,
        "max_offers": max_offers,
        "override_applied": bool(override and len(hard_reasons) == 0 and len(soft_reasons) > 0),
    }
