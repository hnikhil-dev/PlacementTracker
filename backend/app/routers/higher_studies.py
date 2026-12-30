from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.auth import require_admin
from app.database import get_db
from app.routers.placements import read_proof
from app.services.eligibility_service import log_audit, resolve_academic_year


router = APIRouter(prefix="/api/admin/higher-studies", tags=["higher studies"],
                   dependencies=[Depends(require_admin)])


class Admission(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: UUID | None = None
    revision: int = Field(0, ge=0)
    academic_year_id: UUID
    user_id: UUID
    institution: str = Field(min_length=1, max_length=255)
    course: str = Field(min_length=1, max_length=255)
    country: str = Field(min_length=1, max_length=100)
    admission_year: int = Field(ge=1900, le=2199)
    status: Literal["Applied", "Admitted", "Enrolled", "Declined"]
    remarks: str = Field("", max_length=2000)


@router.get("")
def list_admissions(academic_year_id: UUID):
    year = str(academic_year_id)
    with get_db() as cur:
        resolve_academic_year(cur, year)
        cur.execute("""
            SELECT h.*, u.full_name, u.email, s.roll_number, b.code AS branch_code, f.file_name
            FROM higher_studies_records h
            JOIN users u ON u.id = h.user_id
            LEFT JOIN student_academic_records s
                ON s.user_id = h.user_id AND s.academic_year_id = h.academic_year_id
            LEFT JOIN branches b ON b.id = s.branch_id
            LEFT JOIN higher_studies_proofs f ON f.record_id = h.id
            WHERE h.academic_year_id = %s
            ORDER BY u.full_name, u.id
        """, (year,))
        return {"data": cur.fetchall()}


@router.get("/students")
def admission_students(academic_year_id: UUID):
    year = str(academic_year_id)
    with get_db() as cur:
        resolve_academic_year(cur, year)
        # Historical reports need former students from the selected cohort.
        cur.execute("""
            SELECT u.id, u.full_name, u.email, s.roll_number, b.code AS branch_code
            FROM student_academic_records s
            JOIN users u ON u.id = s.user_id AND u.role = 'student'
            LEFT JOIN branches b ON b.id = s.branch_id
            LEFT JOIN higher_studies_records h ON h.academic_year_id = s.academic_year_id AND h.user_id = s.user_id
            WHERE s.academic_year_id = %s AND h.id IS NULL
            ORDER BY u.full_name, u.id
        """, (year,))
        return {"data": cur.fetchall()}


@router.post("")
def save_admission(details: str = Form(...), proof: UploadFile | None = File(None),
                   current_user: dict = Depends(require_admin)):
    try:
        record = Admission.model_validate_json(details)
    except ValidationError as exc:
        error = exc.errors()[0]
        field = " ".join(map(str, error["loc"])).replace("_", " ")
        raise HTTPException(422, f"Check {field or 'the admission details'}. {error['msg']}") from exc

    file = read_proof(proof) if proof else None
    year, student = str(record.academic_year_id), str(record.user_id)
    values = record.model_dump(include={"institution", "course", "country", "admission_year", "status", "remarks"})
    arguments = tuple(values.values())
    with get_db() as cur:
        # Serialize creates and updates for this student and academic year.
        cur.execute("""
            SELECT s.id FROM student_academic_records s
            JOIN users u ON u.id = s.user_id AND u.role = 'student'
            WHERE s.academic_year_id = %s AND s.user_id = %s FOR UPDATE
        """, (year, student))
        if not cur.fetchone():
            raise HTTPException(404, "Choose a student from this academic year.")
        cur.execute("""
            SELECT * FROM higher_studies_records WHERE academic_year_id = %s AND user_id = %s FOR UPDATE
        """, (year, student))
        previous = cur.fetchone()
        if record.id:
            if not previous or previous["id"] != str(record.id):
                raise HTTPException(404, "This admission was not found in the selected academic year.")
            if previous["revision"] != record.revision:
                raise HTTPException(409, "Someone updated this admission. Reopen it to make your changes.")
            record_id = previous["id"]
            cur.execute("""
                UPDATE higher_studies_records
                SET institution=%s, course=%s, country=%s, admission_year=%s, status=%s,
                    remarks=%s, revision=revision+1
                WHERE id=%s
            """, (*arguments, record_id))
        else:
            if previous:
                raise HTTPException(409, "A record already exists for this student. Open it to update their admission.")
            record_id = str(uuid4())
            cur.execute("""
                INSERT INTO higher_studies_records
                    (id, academic_year_id, user_id, institution, course, country, admission_year, status, remarks)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (record_id, year, student, *arguments))
        if file:
            cur.execute("""
                INSERT INTO higher_studies_proofs (record_id, file_name, mime_type, content)
                VALUES (%s, %s, %s, %s) AS incoming
                ON DUPLICATE KEY UPDATE file_name=incoming.file_name, mime_type=incoming.mime_type, content=incoming.content
            """, (record_id, *file))
        log_audit(cur, year, "higher studies", record_id,
                  "ADMISSION_UPDATED" if previous else "ADMISSION_CREATED",
                  {"status": previous["status"]} if previous else None,
                  {"student": student, "status": record.status, "proof_updated": bool(file)}, current_user["id"])
    return {"id": record_id}


@router.get("/{record_id}/proof")
def download_admission_proof(record_id: UUID):
    with get_db() as cur:
        cur.execute("""
            SELECT file_name, mime_type, content FROM higher_studies_proofs WHERE record_id = %s
        """, (str(record_id),))
        proof = cur.fetchone()
    if not proof:
        raise HTTPException(404, "Admission proof is unavailable.")
    suffix = Path(proof["file_name"]).suffix.lower()
    return Response(proof["content"], media_type=proof["mime_type"], headers={
        "Content-Disposition": f'attachment; filename="admission-{record_id}{suffix}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
