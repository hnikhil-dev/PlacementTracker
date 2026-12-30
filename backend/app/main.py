import logging
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from app.config import ALLOWED_ORIGINS, LOCAL_STORAGE_DIR
from app.database import init_db_pool, close_db_pool, get_db
from app.init_db import auto_init_database
from app.services.storage_service import get_local_resume_path
from app.routers import (
    auth,
    internships,
    applications,
    placements,
    higher_studies,
    reports,
    profile,
    skills,
    ai,
    admin,
    academic_years,
    alumni,
    calendar,
    workspace_dashboard,
    exam,
    resume,
    assessments,
    training,
    visits,
    companies,
    notifications,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("placement-tracker.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up Smart Placement Tracker (Local MySQL Enterprise Edition)...")
    LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        init_db_pool()
        auto_init_database()
    except Exception as e:
        logger.error("MySQL database could not be initialized on startup: %s", e)
        logger.warning("Application will run in setup mode. Ensure local MySQL is running and .env is configured.")
    yield
    logger.info("Shutting down Smart Placement Tracker...")
    close_db_pool()


app = FastAPI(
    title="Smart Placement Tracker API",
    version="3.0.0",
    description="Enterprise College-Wide Placement, Exam Section, Training & CRM Platform (Local MySQL)",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Core & Upgraded Routers
app.include_router(auth.router)
app.include_router(academic_years.router)
app.include_router(alumni.router)
app.include_router(calendar.router)
app.include_router(workspace_dashboard.router)
app.include_router(exam.router)
app.include_router(profile.router)
app.include_router(resume.router)
app.include_router(internships.router)
app.include_router(applications.router)
app.include_router(placements.router)
app.include_router(higher_studies.router)
app.include_router(reports.router)
app.include_router(skills.router)
app.include_router(ai.router)
app.include_router(assessments.router)
app.include_router(training.router)
app.include_router(visits.router)
app.include_router(companies.router)
app.include_router(notifications.router)
app.include_router(admin.router)


@app.get("/api/health", tags=["system"])
def health_check():
    try:
        with get_db() as cur:
            cur.execute("SELECT 1 AS ok;")
            row = cur.fetchone()
        return {
            "status": "ok",
            "database": "mysql_connected" if row else "unknown",
            "storage": "local_disk",
            "version": "3.0.0",
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")


@app.get("/uploads/resumes/{file_name}", include_in_schema=False)
def serve_local_resume(file_name: str):
    try:
        target = get_local_resume_path(file_name)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Resume file not found")
    return FileResponse(str(target), media_type="application/pdf", filename=target.name)


# Locate public directory
base_dir = Path(__file__).resolve().parent.parent.parent
public_dir = base_dir / "public"

if public_dir.exists():
    css_dir = public_dir / "css"
    js_dir = public_dir / "js"

    if css_dir.exists():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")
    if js_dir.exists():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(str(public_dir / "index.html"))

    @app.get("/index.html", include_in_schema=False)
    def index_page():
        return FileResponse(str(public_dir / "index.html"))

    @app.get("/register.html", include_in_schema=False)
    def register_page():
        return FileResponse(str(public_dir / "register.html"))

    @app.get("/dashboard.html", include_in_schema=False)
    def dashboard_page():
        return FileResponse(str(public_dir / "dashboard.html"))

    @app.get("/admin.html", include_in_schema=False)
    def admin_page():
        return FileResponse(str(public_dir / "admin.html"))

    @app.get("/exam.html", include_in_schema=False)
    def exam_page():
        return FileResponse(str(public_dir / "exam.html"))

    @app.get("/reset-password.html", include_in_schema=False)
    def reset_password_page():
        return FileResponse(str(public_dir / "reset-password.html"))

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        fav_path = public_dir / "favicon.ico"
        if fav_path.exists():
            return FileResponse(str(fav_path))
        return Response(status_code=204)

    @app.get("/Documentation.html", include_in_schema=False)
    @app.get("/documentation", include_in_schema=False)
    def documentation_page():
        doc_path = base_dir / "Documentation.html"
        if doc_path.exists():
            return FileResponse(str(doc_path))
        return Response(status_code=404)

    @app.get("/Placement_Tracker_Documentation.pdf", include_in_schema=False)
    @app.get("/docs.pdf", include_in_schema=False)
    def documentation_pdf():
        pdf_path = base_dir / "Placement_Tracker_Documentation.pdf"
        if pdf_path.exists():
            return FileResponse(str(pdf_path), media_type="application/pdf", filename="Placement_Tracker_Documentation.pdf")
        return Response(status_code=404)
else:
    logger.warning("Public folder not found at %s", public_dir)
