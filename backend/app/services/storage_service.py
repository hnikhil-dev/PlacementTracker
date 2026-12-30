import logging
import re
from pathlib import Path
from app.config import LOCAL_STORAGE_DIR

logger = logging.getLogger("placement-tracker.storage")

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(file_name: str) -> str:
    base = Path(file_name).name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = "resume.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned


def get_local_resume_path(file_name: str) -> Path:
    """Resolve a safe path inside LOCAL_STORAGE_DIR, preventing directory traversal."""
    LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    safe = _safe_filename(file_name)
    target = (LOCAL_STORAGE_DIR / safe).resolve()
    root = LOCAL_STORAGE_DIR.resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage file path.")
    return target


def upload_resume_pdf(file_name: str, file_bytes: bytes) -> str:
    """
    Saves raw PDF bytes to local disk storage (LOCAL_STORAGE_DIR).
    Returns the local relative download URL served by FastAPI.
    """
    target = get_local_resume_path(file_name)
    target.write_bytes(file_bytes)
    local_url = f"/uploads/resumes/{target.name}"
    logger.info("Resume saved to local disk storage: %s", target)
    return local_url


def delete_resume_pdf(file_name: str) -> bool:
    """Delete a locally stored resume PDF if it exists."""
    target = get_local_resume_path(file_name)
    if target.exists() and target.is_file():
        target.unlink()
        return True
    return False
