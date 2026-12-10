import csv
import io
import json
import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from app.database import get_db
from app.auth import get_current_user, require_admin, require_student
from app.services.eligibility_service import (
    get_active_academic_year,
    resolve_academic_year,
    get_year_policy,
    get_student_assessment_summary,
    log_audit,
)

logger = logging.getLogger("placement-tracker.routers.assessments")
router = APIRouter(prefix="/api/assessments", tags=["assessments"])

VALID_ASSESSMENT_TYPES = (
    "Mock Interview",
    "Language & Soft-Skills",
    "Post-Training Interview Test",
    "Aptitude Mock Test",
)


class RubricParameter(BaseModel):
    key: str
    label: str
    max_marks: float


class UpdateRubricRequest(BaseModel):
    academic_year_id: str | None = None
    assessment_type: str
    parameters: list[RubricParameter]
    qualifying_pct: float = 60.0


class RecordAssessmentRequest(BaseModel):
    academic_year_id: str | None = None
    user_id: str
    assessment_type: str
    round_label: str | None = None
    parameter_scores: dict[str, float] | None = None
    score_obtained: float | None = None
    max_score: float = 100.0
    remarks: str | None = None
    conducted_on: str | None = None


def _get_rubric(cur, year_id: str, assessment_type: str) -> dict | None:
    cur.execute("""
        SELECT id, academic_year_id, assessment_type, parameters, qualifying_pct
        FROM public.assessment_rubrics
        WHERE academic_year_id = %s AND assessment_type = %s;
    """, (year_id, assessment_type))
    r = cur.fetchone()
    return dict(r) if r else None


def _evaluate_assessment_entry(
    cur,
    year_id: str,
    policy: dict,
    assessment_type: str,
    parameter_scores: dict[str, float] | None,
    score_obtained: float | None,
    max_score: float,
) -> tuple[float, float, bool, list, dict]:
    """
    Computes score_obtained, max_score, passed, rubric_snapshot, clean_params
    for either rubric-based interviews or numeric Language/Aptitude tests (Loophole 2.5).
    """
    if assessment_type in ("Mock Interview", "Post-Training Interview Test"):
        rubric = _get_rubric(cur, year_id, assessment_type)
        params_def = rubric["parameters"] if rubric else []
        qualifying_pct = float(rubric["qualifying_pct"]) if rubric else 60.0
        if assessment_type == "Mock Interview":
            qualifying_pct = float(policy.get("min_mock_interview_pct") or qualifying_pct)

        if parameter_scores and isinstance(params_def, list) and len(params_def) > 0:
            total_max = 0.0
            total_obt = 0.0
            clean_params = {}
            for item in params_def:
                k = item.get("key")
                m_max = float(item.get("max_marks") or 0)
                total_max += m_max
                val = float(parameter_scores.get(k, 0))
                if val < 0 or val > m_max:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Score for '{item.get('label', k)}' ({val}) must be between 0 and {m_max}."
                    )
                clean_params[k] = val
                total_obt += val
            pct = (total_obt / total_max * 100.0) if total_max > 0 else 0.0
            return total_obt, total_max, (pct >= qualifying_pct), params_def, clean_params

        # Fallback if admin enters raw score directly for an interview
        if score_obtained is None or max_score <= 0 or score_obtained < 0 or score_obtained > max_score:
            raise HTTPException(status_code=400, detail="Valid parameter_scores or score_obtained (0..max_score) required.")
        pct = (score_obtained / max_score) * 100.0
        return float(score_obtained), float(max_score), (pct >= qualifying_pct), params_def, (parameter_scores or {})

    # Numeric tests: Language & Soft-Skills, Aptitude Mock Test
    if score_obtained is None or max_score <= 0 or score_obtained < 0 or score_obtained > max_score:
        raise HTTPException(status_code=400, detail="score_obtained must be between 0 and max_score (> 0).")
    pct = (score_obtained / max_score) * 100.0
    if assessment_type == "Language & Soft-Skills":
        cutoff = float(policy.get("min_language_test_pct") or 60.0)
    else:
        cutoff = float(policy.get("min_aptitude_avg_pct") or 60.0)
    return float(score_obtained), float(max_score), (pct >= cutoff), [], {}


@router.get("/rubrics")
def get_rubrics(
    academic_year_id: str | None = Query(None),
    current_user: dict = Depends(get_current_user),
):
    is_staff = current_user.get("role") in ("admin", "exam_section")
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id if is_staff else None)
        cur.execute("""
            SELECT id, academic_year_id, assessment_type, parameters, qualifying_pct
            FROM public.assessment_rubrics
            WHERE academic_year_id = %s
            ORDER BY assessment_type ASC;
        """, (year["id"],))
        rows = cur.fetchall()
    return {
        "status": "success",
        "academic_year": year,
        "data": [
            {
                "id": str(r["id"]),
                "academic_year_id": str(r["academic_year_id"]),
                "assessment_type": r["assessment_type"],
                "parameters": r["parameters"],
                "qualifying_pct": float(r["qualifying_pct"]),
            }
            for r in rows
        ],
    }


@router.put("/rubrics")
def update_rubric(req: UpdateRubricRequest, current_user: dict = Depends(require_admin)):
    if req.assessment_type not in ("Mock Interview", "Post-Training Interview Test"):
        raise HTTPException(status_code=400, detail="Rubrics apply only to 'Mock Interview' or 'Post-Training Interview Test'.")
    if not req.parameters:
        raise HTTPException(status_code=400, detail="At least one rubric parameter is required.")
    if req.qualifying_pct < 0 or req.qualifying_pct > 100:
        raise HTTPException(status_code=400, detail="qualifying_pct must be between 0 and 100.")

    params_json = [{"key": p.key.strip(), "label": p.label.strip(), "max_marks": p.max_marks} for p in req.parameters]

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        cur.execute("""
            INSERT INTO public.assessment_rubrics (academic_year_id, assessment_type, parameters, qualifying_pct)
            VALUES (%s, %s, %s::jsonb, %s)
            ON CONFLICT (academic_year_id, assessment_type) DO UPDATE SET
                parameters = EXCLUDED.parameters,
                qualifying_pct = EXCLUDED.qualifying_pct
            RETURNING id, assessment_type, parameters, qualifying_pct;
        """, (year["id"], req.assessment_type, json.dumps(params_json), req.qualifying_pct))
        saved = cur.fetchone()
        log_audit(
            cur, year["id"], "assessment_rubric", str(saved["id"]), "UPDATE_RUBRIC",
            None, {"assessment_type": req.assessment_type, "qualifying_pct": req.qualifying_pct},
            str(current_user["id"]),
        )

    return {
        "status": "success",
        "data": {
            "id": str(saved["id"]),
            "assessment_type": saved["assessment_type"],
            "parameters": saved["parameters"],
            "qualifying_pct": float(saved["qualifying_pct"]),
        },
    }


@router.get("")
def list_assessments(
    academic_year_id: str | None = Query(None),
    assessment_type: str | None = Query(None),
    user_id: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        where = ["ar.academic_year_id = %s"]
        params: list = [year["id"]]
        if assessment_type:
            where.append("ar.assessment_type = %s")
            params.append(assessment_type)
        if user_id:
            where.append("ar.user_id = %s")
            params.append(user_id)

        cur.execute(f"""
            SELECT ar.*, u.full_name, u.email, b.code AS branch_code
            FROM public.assessment_records ar
            JOIN public.users u ON u.id = ar.user_id
            LEFT JOIN public.student_academic_records sar
                ON sar.user_id = ar.user_id AND sar.academic_year_id = ar.academic_year_id
            LEFT JOIN public.branches b ON b.id = sar.branch_id
            WHERE {' AND '.join(where)}
            ORDER BY ar.conducted_on DESC, ar.created_at DESC
            LIMIT 500;
        """, tuple(params))
        rows = cur.fetchall()

    return {
        "status": "success",
        "academic_year": year,
        "data": [
            {
                "id": str(r["id"]),
                "user_id": str(r["user_id"]),
                "full_name": r["full_name"],
                "email": r["email"],
                "branch_code": r.get("branch_code") or "",
                "assessment_type": r["assessment_type"],
                "round_label": r.get("round_label") or "",
                "parameter_scores": r.get("parameter_scores") or {},
                "rubric_snapshot": r.get("rubric_snapshot") or [],
                "score_obtained": float(r["score_obtained"]),
                "max_score": float(r["max_score"]),
                "percentage": float(r["percentage"]),
                "passed": bool(r["passed"]),
                "remarks": r.get("remarks") or "",
                "conducted_on": r["conducted_on"].isoformat() if r.get("conducted_on") else None,
            }
            for r in rows
        ],
    }


@router.post("/record", status_code=status.HTTP_201_CREATED)
def record_assessment(req: RecordAssessmentRequest, current_user: dict = Depends(require_admin)):
    if req.assessment_type not in VALID_ASSESSMENT_TYPES:
        raise HTTPException(status_code=400, detail=f"assessment_type must be one of: {', '.join(VALID_ASSESSMENT_TYPES)}")
    try:
        u_id = str(uuid.UUID(req.user_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_id.")

    with get_db() as cur:
        year = resolve_academic_year(cur, req.academic_year_id)
        policy = get_year_policy(cur, year["id"])

        cur.execute("SELECT id FROM public.users WHERE id = %s AND role = 'student';", (u_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Student not found.")

        obt, max_s, passed, rubric_snap, clean_params = _evaluate_assessment_entry(
            cur, year["id"], policy, req.assessment_type,
            req.parameter_scores, req.score_obtained, req.max_score
        )

        new_id = str(uuid.uuid4())
        cond_date = req.conducted_on or datetime.date.today().isoformat()
        cur.execute("""
            INSERT INTO public.assessment_records (
                id, academic_year_id, user_id, assessment_type, round_label,
                parameter_scores, rubric_snapshot, score_obtained, max_score,
                passed, remarks, conducted_on, recorded_by
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s)
            RETURNING id, percentage, passed;
        """, (
            new_id, year["id"], u_id, req.assessment_type, (req.round_label or "").strip() or None,
            json.dumps(clean_params), json.dumps(rubric_snap), obt, max_s,
            passed, (req.remarks or "").strip() or None, cond_date, str(current_user["id"])
        ))
        saved = cur.fetchone()

    return {
        "status": "success",
        "data": {
            "id": str(saved["id"]),
            "score_obtained": obt,
            "max_score": max_s,
            "percentage": float(saved["percentage"]),
            "passed": bool(saved["passed"]),
        },
    }


@router.post("/import-csv")
async def import_assessments_csv(
    file: UploadFile = File(...),
    academic_year_id: str | None = Query(None),
    current_user: dict = Depends(require_admin),
):
    """
    Two-phase CSV validation & all-or-nothing commit for offline assessment scores (Loophole 3.1).
    Headers: email, assessment_type, round_label, score_obtained, max_score, conducted_on, remarks
    """
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")
    if len(content) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="CSV file exceeds maximum size of 2 MB.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    rows_raw = list(reader)
    if not rows_raw:
        raise HTTPException(status_code=400, detail="CSV contains no data rows.")
    if len(rows_raw) > 5000:
        raise HTTPException(status_code=400, detail="CSV exceeds maximum 5,000 rows per import.")

    errors = []
    prepared = []

    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        policy = get_year_policy(cur, year["id"])

        for idx, raw in enumerate(rows_raw, start=2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            email = row.get("email", "").lower()
            a_type = row.get("assessment_type", "")
            if not email:
                errors.append({"row_number": idx, "email": "", "error_message": "Missing email"})
                continue
            if a_type not in VALID_ASSESSMENT_TYPES:
                errors.append({"row_number": idx, "email": email, "error_message": f"Invalid assessment_type '{a_type}'"})
                continue

            cur.execute("""
                SELECT u.id
                FROM public.users u
                JOIN public.student_academic_records sar ON sar.user_id = u.id AND sar.academic_year_id = %s
                WHERE lower(u.email) = %s AND u.role = 'student';
            """, (year["id"], email))
            stu = cur.fetchone()
            if not stu:
                errors.append({"row_number": idx, "email": email, "error_message": "Student not enrolled in selected academic year"})
                continue

            try:
                obt = float(row.get("score_obtained") or "")
                max_s = float(row.get("max_score") or 100.0)
                obt_v, max_v, passed_v, rub_snap, clean_p = _evaluate_assessment_entry(
                    cur, year["id"], policy, a_type, None, obt, max_s
                )
            except HTTPException as he:
                errors.append({"row_number": idx, "email": email, "error_message": he.detail})
                continue
            except ValueError as ve:
                errors.append({"row_number": idx, "email": email, "error_message": f"Invalid number: {ve}"})
                continue

            cond_on = row.get("conducted_on") or datetime.date.today().isoformat()
            prepared.append({
                "user_id": str(stu["id"]),
                "assessment_type": a_type,
                "round_label": row.get("round_label") or None,
                "parameter_scores": clean_p,
                "rubric_snapshot": rub_snap,
                "score_obtained": obt_v,
                "max_score": max_v,
                "passed": passed_v,
                "remarks": row.get("remarks") or None,
                "conducted_on": cond_on,
            })

        if errors:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": f"CSV validation failed on {len(errors)} row(s). No records were committed.",
                    "errors": errors,
                },
            )

        for item in prepared:
            cur.execute("""
                INSERT INTO public.assessment_records (
                    academic_year_id, user_id, assessment_type, round_label,
                    parameter_scores, rubric_snapshot, score_obtained, max_score,
                    passed, remarks, conducted_on, recorded_by
                )
                VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s);
            """, (
                year["id"], item["user_id"], item["assessment_type"], item["round_label"],
                json.dumps(item["parameter_scores"]), json.dumps(item["rubric_snapshot"]),
                item["score_obtained"], item["max_score"], item["passed"],
                item["remarks"], item["conducted_on"], str(current_user["id"]),
            ))

    return {"status": "success", "message": f"Imported {len(prepared)} assessment records.", "rows_inserted": len(prepared)}


@router.get("/my")
def get_my_assessments(current_user: dict = Depends(require_student)):
    with get_db() as cur:
        year = get_active_academic_year(cur)
        summary = get_student_assessment_summary(cur, current_user["id"], year["id"])
        cur.execute("""
            SELECT id, assessment_type, round_label, parameter_scores, rubric_snapshot,
                   score_obtained, max_score, percentage, passed, remarks, conducted_on, created_at
            FROM public.assessment_records
            WHERE user_id = %s AND academic_year_id = %s
            ORDER BY conducted_on DESC, created_at DESC;
        """, (current_user["id"], year["id"]))
        rows = cur.fetchall()

    return {
        "status": "success",
        "academic_year": year,
        "summary": summary,
        "data": [
            {
                "id": str(r["id"]),
                "assessment_type": r["assessment_type"],
                "round_label": r.get("round_label") or "",
                "parameter_scores": r.get("parameter_scores") or {},
                "rubric_snapshot": r.get("rubric_snapshot") or [],
                "score_obtained": float(r["score_obtained"]),
                "max_score": float(r["max_score"]),
                "percentage": float(r["percentage"]),
                "passed": bool(r["passed"]),
                "remarks": r.get("remarks") or "",
                "conducted_on": r["conducted_on"].isoformat() if r.get("conducted_on") else None,
            }
            for r in rows
        ],
    }
