"""Staff placement register. Application offers keep their original application status contract."""
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypdf import PdfReader

from app.auth import require_admin
from app.database import get_db
from app.services.eligibility_service import (
    create_notification, get_student_academic_record, get_student_offers_count,
    get_year_policy, log_audit, resolve_academic_year,
)

router = APIRouter(prefix="/api/admin/placements", tags=["placements"], dependencies=[Depends(require_admin)])
CLOSED = {"Declined", "Revoked", "Declined / revoked"}
MAX_FILE = 5 * 1024 * 1024


class Placement(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: UUID | None = None
    revision: int = 0
    academic_year_id: UUID
    user_id: UUID
    company_name: str = Field(min_length=1, max_length=255)
    role_title: str = Field(min_length=1, max_length=255)
    package_lpa: Decimal | None = Field(None, gt=0, max_digits=8, decimal_places=2)
    source: Literal["On campus", "Off campus"]
    location: str = Field("", max_length=255)
    selection_date: date
    expected_joining: date | None = None
    joined_on: date | None = None
    status: Literal["Offered", "Accepted", "Joined", "Declined", "Revoked", "Declined / revoked"]
    confirmation: Literal["Offer letter", "Email", "Company list", "Phone", "WhatsApp", "Other"] | None = None
    remarks: str = Field("", max_length=2000)
    closure_reason: str = Field("", max_length=500)

    def validate_dates(self):
        if self.selection_date > date.today():
            raise HTTPException(422, "Selection date cannot be in the future.")
        if self.expected_joining and self.expected_joining < self.selection_date:
            raise HTTPException(422, "Expected joining date must be on or after selection.")
        if self.status == "Joined":
            if not self.joined_on or not self.selection_date <= self.joined_on <= date.today():
                raise HTTPException(422, "Enter the actual joining date between selection and today.")
        elif self.joined_on:
            raise HTTPException(422, "Only joined students can have an actual joining date.")
        if self.status in CLOSED and not self.closure_reason:
            raise HTTPException(422, "Enter the reason for closing this offer.")


def read_proof(upload: UploadFile):
    data = upload.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "Each proof must be 5 MB or smaller.")
    name = Path((upload.filename or "").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}.get(ext)
    if not mime or not data or len(name) > 200 or not name.isprintable():
        raise HTTPException(422, "Choose a PDF, JPG or PNG with a short file name.")
    try:
        if ext == ".pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                raise ValueError()
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted or not reader.trailer.get("/Root"):
                raise ValueError()
        else:
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as image:
                if Image.MIME.get(image.format) != mime or image.width * image.height > 25000000:
                    raise ValueError()
                image.verify()
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as image:
                image.load()
    except Exception as exc:
        raise HTTPException(422, "Choose a readable, unlocked PDF or a valid JPG or PNG image.") from exc
    return name, mime, data


@router.get("")
def list_placements(academic_year_id: UUID):
    year = str(academic_year_id)
    with get_db() as cur:
        resolve_academic_year(cur, year)
        cur.execute("""
            SELECT p.*, u.full_name, u.email, s.roll_number, s.batch_year, b.code AS branch_code
            FROM placement_records p JOIN users u ON u.id=p.user_id
            LEFT JOIN student_academic_records s ON s.user_id=p.user_id AND s.academic_year_id=p.academic_year_id
            LEFT JOIN branches b ON b.id=s.branch_id
            WHERE p.academic_year_id=%s
            ORDER BY p.updated_at DESC, p.id
        """, (year,))
        rows = list(cur.fetchall())
        by_id = {r["id"]: r for r in rows}
        for row in rows:
            row["proofs"] = []
        cur.execute("""
            SELECT f.id, f.placement_id, f.file_name FROM placement_proofs f
            JOIN placement_records p ON p.id=f.placement_id WHERE p.academic_year_id=%s
            ORDER BY f.file_name
        """, (year,))
        for proof in cur.fetchall():
            by_id[proof["placement_id"]]["proofs"].append(proof)
    return {"data": rows}


@router.get("/proofs/{proof_id}")
def download_proof(proof_id: UUID):
    with get_db() as cur:
        cur.execute("SELECT file_name, mime_type, content FROM placement_proofs WHERE id=%s", (str(proof_id),))
        proof = cur.fetchone()
    if not proof:
        raise HTTPException(404, "This file is unavailable.")
    suffix = Path(proof["file_name"]).suffix.lower()
    return Response(proof["content"], media_type=proof["mime_type"], headers={
        "Content-Disposition": f'attachment; filename="placement-{proof_id}{suffix}"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


def check_offer(cur, record, old, year, student):
    if old:
        if old["revision"] != record.revision:
            raise HTTPException(409, "Another staff member changed this offer. Refresh the register and reopen it.")
        if old["status"] in CLOSED | {"Joined"} and old["status"] != record.status:
            raise HTTPException(409, "This outcome is final. You can still update the offer details.")
        if old["status"] == "Accepted" and record.status == "Offered":
            raise HTTPException(409, "An accepted offer cannot return to Offered.")
        if old["application_id"] and record.source != "On campus":
            raise HTTPException(422, "A drive offer must stay on campus.")
    if record.status == "Declined / revoked" and (not old or old["status"] != record.status):
        raise HTTPException(422, "Choose Declined or Revoked.")
    if record.status in CLOSED:
        return
    cur.execute("""
        SELECT id FROM placement_records WHERE academic_year_id=%s AND user_id=%s
          AND company_name=%s AND role_title=%s AND id<>%s
          AND status IN ('Offered','Accepted','Joined')
    """, (year, student, record.company_name, record.role_title, str(record.id or "")))
    if cur.fetchone():
        raise HTTPException(409, "This student already has this offer. Open it in Placements to update it.")
    if not old:
        cap = int(get_year_policy(cur, year)["max_offers_per_student"])
        if get_student_offers_count(cur, student, year) >= cap:
            raise HTTPException(409, f"This student has reached the limit of {cap} offers for this academic year.")


@router.post("")
def save_placement(details: str = Form(...), proofs: list[UploadFile] = File(default=[]),
                   current_user: dict = Depends(require_admin)):
    try:
        record = Placement.model_validate_json(details)
    except ValidationError as exc:
        error = exc.errors()[0]
        field = " ".join(map(str, error["loc"])).replace("_", " ")
        raise HTTPException(422, f"Check {field or 'the placement details'}. {error['msg']}") from exc
    record.validate_dates()
    if len(proofs) > 3:
        raise HTTPException(422, "Attach up to three files per offer.")
    files = [read_proof(f) for f in proofs]
    year, student = str(record.academic_year_id), str(record.user_id)
    pid, actor = str(record.id or uuid4()), str(current_user["id"])
    with get_db() as cur:
        # Use the same lock order as the Applicants workflow for linked changes.
        if record.id:
            cur.execute("SELECT application_id FROM placement_records WHERE id=%s", (pid,))
            link = cur.fetchone()
            if link and link["application_id"]:
                cur.execute("SELECT id FROM applications WHERE id=%s FOR UPDATE", (link["application_id"],))
                cur.fetchone()
        academic = get_student_academic_record(cur, student, year, lock_for_update=True)
        if not academic and not record.id:
            raise HTTPException(404, "Choose a student from this academic year.")
        old = None
        if record.id:
            cur.execute("""
                SELECT * FROM placement_records WHERE id=%s AND user_id=%s AND academic_year_id=%s FOR UPDATE
            """, (pid, student, year))
            old = cur.fetchone()
            if not old:
                raise HTTPException(404, "Placement not found in this academic year.")
        elif academic["is_graduated"]:
            raise HTTPException(422, "Choose a current student in this academic year.")
        check_offer(cur, record, old, year, student)
        values = record.model_dump(exclude={"id", "revision", "academic_year_id", "user_id"})
        if record.status not in CLOSED:
            values["closure_reason"] = None
        # Only model-defined field names enter the statement. All user values are parameters.
        columns = ", ".join(f"{key}=%s" for key in values)
        if old:
            cur.execute(f"UPDATE placement_records SET {columns}, revision=revision+1 WHERE id=%s",
                        (*values.values(), pid))
        else:
            cur.execute(f"INSERT INTO placement_records SET id=%s, academic_year_id=%s, user_id=%s, {columns}",
                        (pid, year, student, *values.values()))
        if old and old["application_id"] and record.status in CLOSED and old["status"] not in CLOSED:
            cur.execute("""
                UPDATE applications SET status='Offer Declined / Revoked', ai_reason=%s
                WHERE id=%s AND status='Offered'
            """, (record.closure_reason, old["application_id"]))
            if not cur.rowcount:
                raise HTTPException(409, "The application has changed. Refresh and try again.")
            log_audit(cur, year, "application", old["application_id"], "APPLICATION_STATUS_CHANGE",
                      {"status": "Offered"}, {"status": "Offer Declined / Revoked", "outcome": record.status},
                      actor, record.closure_reason)
            create_notification(cur, student, f"Offer update from {record.company_name}",
                                f"{record.role_title} · {record.status}. {record.closure_reason}", "Placement Drive")
        if files:
            cur.execute("SELECT id FROM placement_proofs WHERE placement_id=%s FOR UPDATE", (pid,))
            if len(cur.fetchall()) + len(files) > 3:
                raise HTTPException(422, "An offer can have up to three proof files.")
            for name, mime, content in files:
                cur.execute("""
                    INSERT INTO placement_proofs (id,placement_id,file_name,mime_type,content)
                    VALUES (%s,%s,%s,%s,%s)
                """, (str(uuid4()), pid, name, mime, content))
        log_audit(cur, year, "placement", pid, "PLACEMENT_UPDATED" if old else "PLACEMENT_CREATED",
                  old, {**values, "student": student, "files_added": len(files)}, actor)
    return {"id": pid, "status": "success"}
