import uuid
import logging
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from app.database import get_db, in_placeholders, parse_skills, to_json
from app.auth import get_current_user, require_admin, require_admin_or_exam
from app.init_db import ensure_year_defaults
from app.services.eligibility_service import log_audit

logger = logging.getLogger("placement-tracker.routers.academic_years")
router = APIRouter(prefix="/api", tags=["academic-years"])


class CreateAcademicYearRequest(BaseModel):
    label: str
    start_date: str | None = None
    end_date: str | None = None
    is_active: bool = False


class PromoteCohortRequest(BaseModel):
    source_year_id: str
    target_year_id: str
    fourth_year_mode: str = "graduated"  # "graduated" or "carry_over"
    branch_id: str | None = None
    study_years: list[int] | None = None


class BranchRequest(BaseModel):
    code: str
    name: str
    is_active: bool = True


@router.get("/academic-years")
def list_academic_years(current_user: dict = Depends(require_admin_or_exam)):
    with get_db() as cur:
        cur.execute("""
            SELECT
                ay.id, ay.label, ay.start_date, ay.end_date, ay.is_active, ay.created_at,
                COUNT(sar.id) AS total_students,
                COUNT(CASE WHEN sar.verification_status = 'Verified' THEN 1 END) AS verified_count,
                COUNT(CASE WHEN sar.verification_status = 'Pending' THEN 1 END) AS pending_count,
                COUNT(CASE WHEN sar.verification_status = 'Rejected' THEN 1 END) AS rejected_count,
                (SELECT COUNT(*) FROM internships i WHERE i.academic_year_id = ay.id) AS drives_count
            FROM academic_years ay
            LEFT JOIN student_academic_records sar ON sar.academic_year_id = ay.id
            GROUP BY ay.id
            ORDER BY ay.is_active DESC, ay.label DESC;
        """)
        rows = cur.fetchall()

    result = []
    for r in rows:
        result.append({
            "id": str(r["id"]),
            "label": r["label"],
            "start_date": r["start_date"].isoformat() if r.get("start_date") else None,
            "end_date": r["end_date"].isoformat() if r.get("end_date") else None,
            "is_active": bool(r["is_active"]),
            "total_students": int(r["total_students"] or 0),
            "verified_count": int(r["verified_count"] or 0),
            "pending_count": int(r["pending_count"] or 0),
            "rejected_count": int(r["rejected_count"] or 0),
            "drives_count": int(r["drives_count"] or 0),
            "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
        })
    return {"status": "success", "data": result}


@router.get("/academic-years/active")
def get_active_year_public(current_user: dict = Depends(get_current_user)):
    with get_db() as cur:
        cur.execute("""
            SELECT id, label, start_date, end_date, is_active
            FROM academic_years
            WHERE is_active = TRUE
            LIMIT 1;
        """)
        r = cur.fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="No active academic year found.")
    return {
        "status": "success",
        "data": {
            "id": str(r["id"]),
            "label": r["label"],
            "start_date": r["start_date"].isoformat() if r.get("start_date") else None,
            "end_date": r["end_date"].isoformat() if r.get("end_date") else None,
            "is_active": True,
        }
    }


@router.post("/academic-years", status_code=status.HTTP_201_CREATED)
def create_academic_year(req: CreateAcademicYearRequest, current_user: dict = Depends(require_admin)):
    label = (req.label or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Academic year label is required (e.g. 2026-27).")

    new_id = str(uuid.uuid4())
    with get_db() as cur:
        cur.execute("SELECT id FROM academic_years WHERE LOWER(label) = LOWER(%s);", (label,))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail=f"Academic year '{label}' already exists.")

        if req.is_active:
            cur.execute("UPDATE academic_years SET is_active = FALSE WHERE is_active = TRUE;")

        cur.execute("""
            INSERT INTO academic_years (id, label, start_date, end_date, is_active)
            VALUES (%s, %s, %s, %s, %s);
        """, (new_id, label, req.start_date or None, req.end_date or None, req.is_active))
        cur.execute("SELECT id, label, start_date, end_date, is_active, created_at FROM academic_years WHERE id = %s;", (new_id,))
        created = cur.fetchone()
        ensure_year_defaults(cur, new_id)

        log_audit(
            cur, new_id, "academic_year", new_id, "CREATE_YEAR",
            None, {"label": label, "is_active": req.is_active}, str(current_user["id"])
        )

    return {
        "status": "success",
        "data": {
            "id": str(created["id"]),
            "label": created["label"],
            "start_date": created["start_date"].isoformat() if created.get("start_date") else None,
            "end_date": created["end_date"].isoformat() if created.get("end_date") else None,
            "is_active": bool(created["is_active"]),
        }
    }


@router.put("/academic-years/{year_id}/activate")
def activate_academic_year(year_id: str, current_user: dict = Depends(require_admin)):
    try:
        y_id = str(uuid.UUID(year_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid academic year ID.")

    with get_db() as cur:
        cur.execute("SELECT id, label FROM academic_years WHERE id = %s;", (y_id,))
        target = cur.fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Academic year not found.")

        cur.execute("UPDATE academic_years SET is_active = FALSE WHERE is_active = TRUE;")
        cur.execute("UPDATE academic_years SET is_active = TRUE WHERE id = %s;", (y_id,))
        log_audit(
            cur, y_id, "academic_year", y_id, "ACTIVATE_YEAR",
            None, {"label": target["label"], "is_active": True}, str(current_user["id"])
        )

    return {"status": "success", "message": f"Academic year '{target['label']}' is now active."}


@router.post("/academic-years/promote")
def promote_cohort(req: PromoteCohortRequest, current_user: dict = Depends(require_admin)):
    """
    Promotes cohorts from source_year_id to target_year_id (1st -> 2nd -> 3rd -> 4th).
    Handles 4th-year students via `fourth_year_mode`:
      - "graduated": marks source record is_graduated = TRUE and does not copy to target year.
      - "carry_over": copies unplaced 4th-year students at study_year = 4 into target year.
    """
    if req.source_year_id == req.target_year_id:
        raise HTTPException(status_code=400, detail="Source and target academic years must be different.")
    if req.fourth_year_mode not in ("graduated", "carry_over"):
        raise HTTPException(status_code=400, detail="fourth_year_mode must be 'graduated' or 'carry_over'.")

    try:
        src_id = str(uuid.UUID(req.source_year_id))
        tgt_id = str(uuid.UUID(req.target_year_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid year UUID.")

    promoted = 0
    graduated = 0
    carried_over = 0
    skipped = 0

    with get_db() as cur:
        for yid in (src_id, tgt_id):
            cur.execute("SELECT id FROM academic_years WHERE id = %s;", (yid,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail=f"Academic year {yid} not found.")

        ensure_year_defaults(cur, tgt_id)

        where_parts = ["sar.academic_year_id = %s", "sar.is_graduated = FALSE"]
        params: list = [src_id]
        if req.branch_id:
            where_parts.append("sar.branch_id = %s")
            params.append(req.branch_id)
        if req.study_years:
            where_parts.append(f"sar.study_year IN ({in_placeholders(req.study_years)})")
            params.extend(req.study_years)

        cur.execute(f"""
            SELECT sar.*
            FROM student_academic_records sar
            WHERE {' AND '.join(where_parts)};
        """, tuple(params))
        records = cur.fetchall()

        for rec in records:
            uid = str(rec["user_id"])
            study_yr = int(rec["study_year"])

            # Check if already present in target year
            cur.execute("""
                SELECT id FROM student_academic_records
                WHERE user_id = %s AND academic_year_id = %s;
            """, (uid, tgt_id))
            if cur.fetchone():
                skipped += 1
                continue

            if study_yr == 4:
                if req.fourth_year_mode == "graduated":
                    cur.execute("""
                        UPDATE student_academic_records
                        SET is_graduated = TRUE, updated_at = NOW()
                        WHERE id = %s;
                    """, (str(rec["id"]),))
                    graduated += 1
                    continue
                else:
                    # Carry over unplaced spillover at study_year = 4
                    next_year = 4
                    carried_over += 1
            else:
                next_year = study_yr + 1
                promoted += 1

            cur.execute("""
                INSERT INTO student_academic_records (
                    id, user_id, academic_year_id, branch_id, study_year, is_dse,
                    batch_year, roll_number, tenth_pct, twelfth_pct, diploma_pct,
                    aggregate_pct, cgpa, active_atkt_count,
                    verification_status, marks_locked,
                    career_preference, is_already_employed, consent_signed,
                    english_gradation, expected_companies, expected_locations, expected_package_lpa
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    'Pending', FALSE,
                    %s, %s, FALSE,
                    %s, %s, %s, %s
                );
            """, (
                str(uuid.uuid4()), uid, tgt_id, rec["branch_id"], next_year, bool(rec["is_dse"]),
                rec["batch_year"], rec.get("roll_number"), rec["tenth_pct"], rec["twelfth_pct"],
                rec["diploma_pct"], rec["aggregate_pct"], rec["cgpa"], rec["active_atkt_count"],
                rec.get("career_preference") or "Placement", bool(rec.get("is_already_employed")),
                rec.get("english_gradation"), to_json(parse_skills(rec.get("expected_companies"))),
                to_json(parse_skills(rec.get("expected_locations"))), rec.get("expected_package_lpa"),
            ))

        log_audit(
            cur, tgt_id, "academic_year", tgt_id, "PROMOTE_COHORT",
            {"source_year_id": src_id, "fourth_year_mode": req.fourth_year_mode},
            {"promoted": promoted, "graduated": graduated, "carried_over": carried_over, "skipped": skipped},
            str(current_user["id"]),
        )

    return {
        "status": "success",
        "summary": {
            "promoted": promoted,
            "graduated": graduated,
            "carried_over": carried_over,
            "skipped": skipped,
        }
    }


@router.get("/branches")
def list_branches(include_inactive: bool = False):
    with get_db() as cur:
        if include_inactive:
            cur.execute("SELECT id, code, name, is_active, created_at FROM branches ORDER BY code ASC;")
        else:
            cur.execute("SELECT id, code, name, is_active, created_at FROM branches WHERE is_active = TRUE ORDER BY code ASC;")
        rows = cur.fetchall()
    return {
        "status": "success",
        "data": [
            {
                "id": str(r["id"]),
                "code": r["code"],
                "name": r["name"],
                "is_active": bool(r["is_active"]),
            }
            for r in rows
        ],
    }


@router.post("/branches", status_code=status.HTTP_201_CREATED)
def create_branch(req: BranchRequest, current_user: dict = Depends(require_admin)):
    code = (req.code or "").strip().upper()
    name = (req.name or "").strip()
    if not code or not name:
        raise HTTPException(status_code=400, detail="Branch code and name are required.")

    new_id = str(uuid.uuid4())
    with get_db() as cur:
        cur.execute("SELECT id FROM branches WHERE UPPER(code) = %s OR LOWER(name) = LOWER(%s);", (code, name))
        if cur.fetchone():
            raise HTTPException(status_code=400, detail="Branch code or name already exists.")

        cur.execute("""
            INSERT INTO branches (id, code, name, is_active)
            VALUES (%s, %s, %s, %s);
        """, (new_id, code, name, req.is_active))
        b = {"id": new_id, "code": code, "name": name, "is_active": req.is_active}

    return {"status": "success", "data": {"id": str(b["id"]), "code": b["code"], "name": b["name"], "is_active": bool(b["is_active"])}}


@router.put("/branches/{branch_id}")
def update_branch(branch_id: str, req: BranchRequest, current_user: dict = Depends(require_admin)):
    try:
        b_id = str(uuid.UUID(branch_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid branch ID.")

    with get_db() as cur:
        cur.execute("SELECT id FROM branches WHERE id = %s;", (b_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Branch not found.")
        cur.execute("""
            UPDATE branches
            SET code = %s, name = %s, is_active = %s
            WHERE id = %s;
        """, (req.code.strip().upper(), req.name.strip(), req.is_active, b_id))
        cur.execute("SELECT id, code, name, is_active FROM branches WHERE id = %s;", (b_id,))
        b = cur.fetchone()
    return {"status": "success", "data": {"id": str(b["id"]), "code": b["code"], "name": b["name"], "is_active": bool(b["is_active"])}}
