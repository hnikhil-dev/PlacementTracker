import csv
import io
import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from app.database import get_db
from app.auth import require_admin_or_exam, require_exam_section
from app.services.eligibility_service import (
    resolve_academic_year,
    validate_academic_marks_payload,
    log_audit,
)

logger = logging.getLogger("placement-tracker.routers.exam")
router = APIRouter(
    prefix="/api/exam",
    tags=["exam-section"],
    dependencies=[Depends(require_admin_or_exam)],
)


class ExamVerifyRequest(BaseModel):
    action: str  # "verify", "reject", "unlock", "edit"
    remark: str | None = None
    is_dse: bool | None = None
    study_year: int | None = None
    branch_id: str | None = None
    batch_year: int | None = None
    roll_number: str | None = None
    tenth_pct: float | None = None
    twelfth_pct: float | None = None
    diploma_pct: float | None = None
    aggregate_pct: float | None = None
    cgpa: float | None = None
    active_atkt_count: int | None = None


class CareerTrackAdminChangeRequest(BaseModel):
    career_preference: str
    reason: str | None = None


def _parse_bool(val: str | None) -> bool:
    return str(val or "").strip().lower() in ("true", "1", "yes", "y", "dse")


def _parse_float(val: str | None) -> float | None:
    s = str(val or "").strip()
    if not s:
        return None
    return float(s)


def _parse_int(val: str | None) -> int | None:
    s = str(val or "").strip()
    if not s:
        return None
    return int(float(s))


@router.get("/students")
def list_exam_students(
    academic_year_id: str | None = Query(None),
    branch_id: str | None = Query(None),
    study_year: int | None = Query(None),
    is_dse: bool | None = Query(None),
    verification_status: str | None = Query(None),
    atkt_filter: str | None = Query(None),
    q: str | None = Query(None),
    current_user: dict = Depends(require_admin_or_exam),
):
    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)
        where = ["sar.academic_year_id = %s", "u.role = 'student'"]
        params: list = [year["id"]]

        if branch_id:
            where.append("sar.branch_id = %s")
            params.append(branch_id)
        if study_year is not None:
            where.append("sar.study_year = %s")
            params.append(study_year)
        if is_dse is not None:
            where.append("sar.is_dse = %s")
            params.append(is_dse)
        if verification_status:
            where.append("sar.verification_status = %s")
            params.append(verification_status)
        if atkt_filter == "zero":
            where.append("COALESCE(sar.active_atkt_count, 0) = 0 AND sar.active_atkt_count IS NOT NULL")
        elif atkt_filter == "carrying":
            where.append("COALESCE(sar.active_atkt_count, 0) > 0")
        if q and q.strip():
            like = f"%{q.strip()}%"
            where.append("(u.full_name ILIKE %s OR u.email ILIKE %s OR COALESCE(sar.roll_number, '') ILIKE %s)")
            params.extend([like, like, like])

        cur.execute(f"""
            SELECT
                sar.*,
                u.full_name, u.email,
                b.code AS branch_code, b.name AS branch_name
            FROM public.student_academic_records sar
            JOIN public.users u ON u.id = sar.user_id
            LEFT JOIN public.branches b ON b.id = sar.branch_id
            WHERE {' AND '.join(where)}
            ORDER BY
                CASE sar.verification_status WHEN 'Pending' THEN 0 WHEN 'Rejected' THEN 1 ELSE 2 END,
                u.full_name ASC;
        """, tuple(params))
        rows = cur.fetchall()

    formatted = []
    for r in rows:
        formatted.append({
            "record_id": str(r["id"]),
            "user_id": str(r["user_id"]),
            "academic_year_id": str(r["academic_year_id"]),
            "full_name": r["full_name"],
            "email": r["email"],
            "roll_number": r.get("roll_number") or "",
            "branch_id": str(r["branch_id"]) if r.get("branch_id") else None,
            "branch_code": r.get("branch_code") or "",
            "branch_name": r.get("branch_name") or "",
            "study_year": r["study_year"],
            "is_dse": bool(r["is_dse"]),
            "batch_year": r.get("batch_year"),
            "tenth_pct": float(r["tenth_pct"]) if r.get("tenth_pct") is not None else None,
            "twelfth_pct": float(r["twelfth_pct"]) if r.get("twelfth_pct") is not None else None,
            "diploma_pct": float(r["diploma_pct"]) if r.get("diploma_pct") is not None else None,
            "aggregate_pct": float(r["aggregate_pct"]) if r.get("aggregate_pct") is not None else None,
            "cgpa": float(r["cgpa"]) if r.get("cgpa") is not None else None,
            "active_atkt_count": r.get("active_atkt_count"),
            "verification_status": r["verification_status"],
            "marks_locked": bool(r["marks_locked"]),
            "exam_remark": r.get("exam_remark") or "",
            "verified_at": r["verified_at"].isoformat() if r.get("verified_at") else None,
            "career_preference": r.get("career_preference") or "Placement",
            "consent_signed": bool(r.get("consent_signed")),
            "is_graduated": bool(r.get("is_graduated")),
        })

    return {"status": "success", "academic_year": year, "data": formatted}


@router.put("/students/{record_id}/verify")
def verify_or_update_student_marks(
    record_id: str,
    req: ExamVerifyRequest,
    current_user: dict = Depends(require_admin_or_exam),
):
    action = (req.action or "").strip().lower()
    if action not in ("verify", "reject", "unlock", "edit"):
        raise HTTPException(status_code=400, detail="action must be 'verify', 'reject', 'unlock', or 'edit'.")

    if action in ("verify", "reject", "unlock", "edit") and current_user.get("role") not in ("exam_section", "admin"):
        raise HTTPException(status_code=403, detail="Unauthorized.")

    # Only Exam Section should verify/reject/unlock marks in strict college governance,
    # unless Admin is explicitly acting as fallback when Exam Section delegates.
    if action in ("verify", "reject", "unlock") and current_user.get("role") != "exam_section":
        raise HTTPException(status_code=403, detail="Only Exam Section officers can verify, reject, or unlock official marks.")

    try:
        r_id = str(uuid.UUID(record_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid record ID.")

    with get_db() as cur:
        cur.execute("SELECT * FROM public.student_academic_records WHERE id = %s FOR UPDATE;", (r_id,))
        existing = cur.fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Student academic record not found.")

        old_snapshot = {
            "is_dse": existing["is_dse"],
            "tenth_pct": existing["tenth_pct"],
            "twelfth_pct": existing["twelfth_pct"],
            "diploma_pct": existing["diploma_pct"],
            "aggregate_pct": existing["aggregate_pct"],
            "cgpa": existing["cgpa"],
            "active_atkt_count": existing["active_atkt_count"],
            "verification_status": existing["verification_status"],
            "marks_locked": existing["marks_locked"],
            "exam_remark": existing.get("exam_remark"),
        }

        is_dse = req.is_dse if req.is_dse is not None else bool(existing["is_dse"])
        tenth = req.tenth_pct if req.tenth_pct is not None else (float(existing["tenth_pct"]) if existing["tenth_pct"] is not None else None)
        twelfth = req.twelfth_pct if req.twelfth_pct is not None else (float(existing["twelfth_pct"]) if existing["twelfth_pct"] is not None else None)
        diploma = req.diploma_pct if req.diploma_pct is not None else (float(existing["diploma_pct"]) if existing["diploma_pct"] is not None else None)
        agg = req.aggregate_pct if req.aggregate_pct is not None else (float(existing["aggregate_pct"]) if existing["aggregate_pct"] is not None else None)
        cgpa = req.cgpa if req.cgpa is not None else (float(existing["cgpa"]) if existing["cgpa"] is not None else None)
        atkt = req.active_atkt_count if req.active_atkt_count is not None else existing["active_atkt_count"]
        study_year = req.study_year if req.study_year is not None else existing["study_year"]
        branch_id = req.branch_id if req.branch_id is not None else (str(existing["branch_id"]) if existing.get("branch_id") else None)
        batch_year = req.batch_year if req.batch_year is not None else existing["batch_year"]
        roll_number = req.roll_number.strip() if req.roll_number is not None else existing.get("roll_number")

        if study_year not in (1, 2, 3, 4):
            raise HTTPException(status_code=400, detail="study_year must be 1, 2, 3, or 4.")

        clean_twelfth, clean_diploma = validate_academic_marks_payload(
            is_dse=is_dse,
            tenth_pct=tenth,
            twelfth_pct=twelfth,
            diploma_pct=diploma,
            aggregate_pct=agg,
            cgpa=cgpa,
            active_atkt_count=atkt,
            require_complete=(action == "verify"),
        )

        now = datetime.datetime.now(datetime.timezone.utc)
        if action == "verify":
            new_status = "Verified"
            new_locked = True
            new_remark = req.remark or ""
            verified_by = str(current_user["id"])
            verified_at = now
        elif action == "reject":
            if not (req.remark and req.remark.strip()):
                raise HTTPException(status_code=400, detail="A rejection remark is required so the student knows what to fix.")
            new_status = "Rejected"
            new_locked = False
            new_remark = req.remark.strip()
            verified_by = str(current_user["id"])
            verified_at = now
        elif action == "unlock":
            new_status = "Pending"
            new_locked = False
            new_remark = req.remark or "Unlocked by Exam Section for corrections"
            verified_by = existing.get("verified_by")
            verified_at = existing.get("verified_at")
        else:  # edit (only edits marks; keeps existing lock/status unless specified)
            new_status = existing["verification_status"]
            new_locked = existing["marks_locked"]
            new_remark = req.remark if req.remark is not None else existing.get("exam_remark")
            verified_by = existing.get("verified_by")
            verified_at = existing.get("verified_at")

        cur.execute("""
            UPDATE public.student_academic_records
            SET is_dse = %s,
                study_year = %s,
                branch_id = %s,
                batch_year = %s,
                roll_number = %s,
                tenth_pct = %s,
                twelfth_pct = %s,
                diploma_pct = %s,
                aggregate_pct = %s,
                cgpa = %s,
                active_atkt_count = %s,
                verification_status = %s,
                marks_locked = %s,
                exam_remark = %s,
                verified_by = %s,
                verified_at = %s,
                updated_at = NOW()
            WHERE id = %s
            RETURNING *;
        """, (
            is_dse, study_year, branch_id, batch_year, roll_number,
            tenth, clean_twelfth, clean_diploma, agg, cgpa, atkt,
            new_status, new_locked, new_remark, verified_by, verified_at, r_id
        ))
        updated = cur.fetchone()

        # Sync legacy users fields for active academic year backward compatibility
        cur.execute("SELECT is_active FROM public.academic_years WHERE id = %s;", (str(existing["academic_year_id"]),))
        yr_row = cur.fetchone()
        if yr_row and yr_row["is_active"]:
            b_name = None
            if branch_id:
                cur.execute("SELECT code FROM public.branches WHERE id = %s;", (branch_id,))
                br = cur.fetchone()
                if br:
                    b_name = br["code"]
            cur.execute("""
                UPDATE public.users
                SET cgpa = %s,
                    batch_year = COALESCE(%s, batch_year),
                    department = COALESCE(%s, department),
                    college_verified = %s
                WHERE id = %s;
            """, (cgpa, batch_year, b_name, (new_status == "Verified"), str(existing["user_id"])))

        log_audit(
            cur,
            str(existing["academic_year_id"]),
            "student_academic_record",
            r_id,
            f"EXAM_{action.upper()}",
            old_snapshot,
            {
                "is_dse": is_dse, "tenth_pct": tenth, "twelfth_pct": clean_twelfth,
                "diploma_pct": clean_diploma, "aggregate_pct": agg, "cgpa": cgpa,
                "active_atkt_count": atkt, "verification_status": new_status,
                "marks_locked": new_locked, "exam_remark": new_remark,
            },
            str(current_user["id"]),
            reason=new_remark,
        )

    return {
        "status": "success",
        "message": f"Record {action} completed.",
        "data": {
            "record_id": str(updated["id"]),
            "verification_status": updated["verification_status"],
            "marks_locked": bool(updated["marks_locked"]),
            "exam_remark": updated.get("exam_remark") or "",
        },
    }


@router.post("/students/import-csv")
async def import_official_marks_csv(
    file: UploadFile = File(...),
    academic_year_id: str | None = Query(None),
    verify_and_lock: bool = Query(True),
    current_user: dict = Depends(require_exam_section),
):
    """
    Two-phase CSV import (Loophole 3.1):
    Phase 1: Validate every row completely (dry-run). If ANY row fails, return 400 with structured row errors.
    Phase 2: All-or-nothing DB commit inside one transaction.
    Expected CSV headers:
      email, tenth_pct, twelfth_pct, diploma_pct, aggregate_pct, cgpa, active_atkt_count, is_dse (optional), roll_number (optional)
    """
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV file is missing header row.")

    rows_raw = list(reader)
    if not rows_raw:
        raise HTTPException(status_code=400, detail="CSV file contains no data rows.")

    errors = []
    validated_updates = []

    with get_db() as cur:
        year = resolve_academic_year(cur, academic_year_id)

        for idx, raw in enumerate(rows_raw, start=2):  # 1 is header
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            email = row.get("email", "").lower()
            if not email:
                errors.append({"row_number": idx, "email": "", "error_message": "Missing email"})
                continue

            cur.execute("""
                SELECT sar.id, sar.user_id, sar.is_dse, sar.roll_number,
                       sar.tenth_pct, sar.twelfth_pct, sar.diploma_pct,
                       sar.aggregate_pct, sar.cgpa, sar.active_atkt_count
                FROM public.users u
                JOIN public.student_academic_records sar
                    ON sar.user_id = u.id AND sar.academic_year_id = %s
                WHERE lower(u.email) = %s AND u.role = 'student';
            """, (year["id"], email))
            rec = cur.fetchone()
            if not rec:
                errors.append({"row_number": idx, "email": email, "error_message": "Student not enrolled in selected academic year"})
                continue

            try:
                is_dse = _parse_bool(row["is_dse"]) if row.get("is_dse") else bool(rec["is_dse"])
                tenth = _parse_float(row.get("tenth_pct"))
                twelfth = _parse_float(row.get("twelfth_pct"))
                diploma = _parse_float(row.get("diploma_pct"))
                agg = _parse_float(row.get("aggregate_pct"))
                cgpa = _parse_float(row.get("cgpa"))
                atkt = _parse_int(row.get("active_atkt_count"))
                roll_num = row.get("roll_number") or rec.get("roll_number")

                clean_twelfth, clean_diploma = validate_academic_marks_payload(
                    is_dse=is_dse,
                    tenth_pct=tenth,
                    twelfth_pct=twelfth,
                    diploma_pct=diploma,
                    aggregate_pct=agg,
                    cgpa=cgpa,
                    active_atkt_count=atkt,
                    require_complete=verify_and_lock,
                )
            except HTTPException as he:
                errors.append({"row_number": idx, "email": email, "error_message": he.detail})
                continue
            except ValueError as ve:
                errors.append({"row_number": idx, "email": email, "error_message": f"Invalid numeric format: {ve}"})
                continue

            validated_updates.append({
                "record_id": str(rec["id"]),
                "user_id": str(rec["user_id"]),
                "email": email,
                "is_dse": is_dse,
                "roll_number": roll_num,
                "tenth_pct": tenth,
                "twelfth_pct": clean_twelfth,
                "diploma_pct": clean_diploma,
                "aggregate_pct": agg,
                "cgpa": cgpa,
                "active_atkt_count": atkt,
            })

        # Phase 1 abort on ANY row failure (no partial writes)
        if errors:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": f"CSV validation failed on {len(errors)} row(s). No records were modified.",
                    "errors": errors,
                },
            )

        # Phase 2 all-or-nothing commit
        now = datetime.datetime.now(datetime.timezone.utc)
        for item in validated_updates:
            cur.execute("""
                UPDATE public.student_academic_records
                SET is_dse = %s,
                    roll_number = %s,
                    tenth_pct = %s,
                    twelfth_pct = %s,
                    diploma_pct = %s,
                    aggregate_pct = %s,
                    cgpa = %s,
                    active_atkt_count = %s,
                    verification_status = CASE WHEN %s THEN 'Verified' ELSE verification_status END,
                    marks_locked = CASE WHEN %s THEN TRUE ELSE marks_locked END,
                    verified_by = CASE WHEN %s THEN %s ELSE verified_by END,
                    verified_at = CASE WHEN %s THEN %s ELSE verified_at END,
                    updated_at = NOW()
                WHERE id = %s;
            """, (
                item["is_dse"], item["roll_number"],
                item["tenth_pct"], item["twelfth_pct"], item["diploma_pct"],
                item["aggregate_pct"], item["cgpa"], item["active_atkt_count"],
                verify_and_lock, verify_and_lock, verify_and_lock, str(current_user["id"]),
                verify_and_lock, now, item["record_id"],
            ))

            if year["is_active"] and verify_and_lock:
                cur.execute("""
                    UPDATE public.users
                    SET cgpa = COALESCE(%s, cgpa), college_verified = TRUE
                    WHERE id = %s;
                """, (item["cgpa"], item["user_id"]))

        log_audit(
            cur, year["id"], "student_academic_record", None, "EXAM_CSV_IMPORT",
            None, {"rows_updated": len(validated_updates), "verified": verify_and_lock},
            str(current_user["id"]),
        )

    return {
        "status": "success",
        "message": f"Successfully imported {len(validated_updates)} student academic records.",
        "rows_updated": len(validated_updates),
    }


@router.put("/students/{record_id}/career-track")
def admin_exam_update_career_track(
    record_id: str,
    req: CareerTrackAdminChangeRequest,
    current_user: dict = Depends(require_admin_or_exam),
):
    """
    Allows Admin or Exam Section to change a student's career track after applications are active,
    auto-withdrawing pending 'Applied' applications if switched to 'Already Employed' (Loophole 1.3).
    """
    valid_tracks = ("Placement", "Higher Studies", "Startup", "Already Employed")
    if req.career_preference not in valid_tracks:
        raise HTTPException(status_code=400, detail=f"Invalid career_preference. Must be one of: {', '.join(valid_tracks)}")

    try:
        r_id = str(uuid.UUID(record_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid record ID.")

    with get_db() as cur:
        cur.execute("SELECT * FROM public.student_academic_records WHERE id = %s FOR UPDATE;", (r_id,))
        rec = cur.fetchone()
        if not rec:
            raise HTTPException(status_code=404, detail="Record not found.")

        is_emp = req.career_preference == "Already Employed"
        cur.execute("""
            UPDATE public.student_academic_records
            SET career_preference = %s,
                is_already_employed = %s,
                updated_at = NOW()
            WHERE id = %s;
        """, (req.career_preference, is_emp, r_id))

        withdrawn = 0
        if is_emp:
            cur.execute("""
                DELETE FROM public.applications a
                USING public.internships i
                WHERE a.internship_id = i.id
                  AND a.user_id = %s
                  AND i.academic_year_id = %s
                  AND a.status = 'Applied';
            """, (str(rec["user_id"]), str(rec["academic_year_id"])))
            withdrawn = cur.rowcount

        log_audit(
            cur, str(rec["academic_year_id"]), "student_academic_record", r_id, "CAREER_TRACK_CHANGE",
            {"career_preference": rec.get("career_preference"), "is_already_employed": rec.get("is_already_employed")},
            {"career_preference": req.career_preference, "is_already_employed": is_emp, "withdrawn_pending_apps": withdrawn},
            str(current_user["id"]),
            reason=req.reason,
        )

    return {
        "status": "success",
        "message": f"Career preference updated to '{req.career_preference}'.",
        "withdrawn_pending_applications": withdrawn,
    }
