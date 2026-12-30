# Smart Student Placement Manager (AI-Powered)
### Python FastAPI & Local MySQL Enterprise Edition

An enterprise-grade, college-wide placement and internship tracker platform. The application is built with a high-performance **Python FastAPI** backend, connects to a **local MySQL 8.x** database, utilizes **local disk storage** (`uploads/resumes/`) for PDF uploads, generates server-side **ReportLab ATS Resume PDFs**, and includes an offline 17-subject quiz bank (with optional **Google Gemini AI** support).

The frontend is a responsive **Navy & Emerald ERP UI** served directly by the FastAPI web server.

> **First time setting up?**
> Check out **[SETUP_GUIDE.md](SETUP_GUIDE.md)** for step-by-step local MySQL setup and 1-click launch instructions!

---

## Table of Contents
1. [System Architecture](#system-architecture)
2. [Technology Stack](#technology-stack)
3. [Environment Configuration](#environment-configuration)
4. [Automatic Database Initialization](#automatic-database-initialization)
5. [Running the Application Locally](#running-the-application-locally)
6. [Deployment to Production](#deployment-to-production)
7. [Project Structure](#project-structure)
8. [Default Credentials](#default-credentials)

---

## System Architecture

The application is structured as a single, cohesive deployment:
*   **Python FastAPI Backend (`backend/`)**: Exposes clean, JWT-secured REST APIs under `/api/*`, provides interactive Swagger UI at `/docs`, and serves static web pages and assets (`public/`).
*   **Static Glassmorphism Frontend (`public/`)**: Modern UI featuring responsive views for students (`dashboard.html`), placement officers (`admin.html`), registration, login, and password recovery.
*   **Database (Local MySQL 8.x)**: Relational data model mapping academic years, branches, exam-verified academic records, drives, applications, assessments, training, visits, CRM, and audit logs.
*   **Storage (Local Disk Storage)**: Dedicated local `uploads/resumes/` directory (`LOCAL_STORAGE_DIR`) serving PDF files directly with path-traversal protection, alongside server-generated ReportLab ATS resumes.
*   **AI (Google Gemini)**: Generates dynamic skill-verification multiple-choice quizzes and tailored 30-day learning roadmaps (with YouTube and tutorial references) based on skill gap analysis. Includes an offline fallback question engine for 15+ technologies.
*   **Resume Parser**: Automated PDF text extraction (`pypdf`) and regex skill matcher cross-referenced against the master skills catalog.

---

## Technology Stack

*   **Backend**: Python 3.9+, FastAPI, Uvicorn (ASGI server), Pydantic v2
*   **Database**: Local MySQL 8.x, `PyMySQL` threaded connection pooling
*   **Security**: Stateless JWT (`python-jose`), BCrypt password hashing (10 salt rounds)
*   **Frontend**: HTML5, CSS3 (Glassmorphism design system), Vanilla ES6 JavaScript (Fetch API client)
*   **AI Integration**: Google Gemini AI (Pro & Flash models) with offline local MCQ question banks
*   **PDF Extraction**: `pypdf` for fast, lightweight in-memory PDF parsing and skill detection
*   **Documentation Generator**: ReportLab 5.0 for dynamic enterprise PDF reports

---

## Environment Configuration

Create a `.env` file in the root folder of the project (or copy `.env.example`). The backend automatically parses these settings at startup:

```env
# Server Port (Default: 3000 or 8080)
PORT=3000

# Local MySQL Database Connection
DB_HOST=localhost
DB_PORT=3306
DB_NAME=placement_tracker
DB_USER=placement_user
DB_PASS=your_mysql_password
DB_CHARSET=utf8mb4

# Local Disk Storage
LOCAL_STORAGE_DIR=uploads/resumes

# Security (JWT Signature Secret - min 32 characters)
JWT_SECRET="<generate-strong-32-char-random-secret>"

# Google Gemini AI Key (from Google AI Studio)
GEMINI_API_KEY="your_gemini_api_key_here"

# Email Configuration (SMTP for Password Recovery)
EMAIL_USER="your_email@gmail.com"
EMAIL_PASS="your_smtp_app_password"

# Production Hardening (Optional)
# ALLOWED_EMAIL_DOMAINS="college.edu,ac.in"
# DISABLE_DEFAULT_USER_SEED="true"
# STRICT_SECURITY="true"
```

---

## Automatic Database Initialization

The backend features **Automatic Self-Bootstrapping**:
1. When you start the application with a fresh MySQL database, it automatically executes `mysql_setup.sql` to create all 21 required tables, constraints, and indexes.
2. It seeds the master catalog of 160+ industry skills.
3. If no administrator exists, it automatically provisions the default administrator account.
4. If no internships are found, it seeds initial job postings from Google, Microsoft, Amazon, Meta, and TCS.

---

## Running the Application Locally

### Method A: Super-Smart One-Click Runner (Windows)
Double-click `run.bat` in the root folder.
* Automatically verifies if Python is installed (downloads & installs it silently if missing).
* Automatically creates a clean `.venv` virtual environment.
* Automatically installs all dependencies (`pip install -r backend/requirements.txt`).
* Automatically verifies database tables and master seed data.
* Automatically opens your default web browser to `http://localhost:3000/index.html`.

### Method B: One-Click Runner (macOS / Linux)
Open a terminal in the root folder:
```bash
chmod +x run.sh
./run.sh
```

### Method C: Manual Python CLI
```bash
# 1. Create and activate virtual environment
python -m venv .venv

# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# 2. Install dependencies
pip install -r backend/requirements.txt

# 3. Start the application
python backend/run.py
```

### Method D: Docker Compose
```bash
docker compose up --build
```
Access at: `http://localhost:3000/index.html` (or `http://localhost:8080/index.html`).

---

## Deployment to Production

### Option 1: Railway.app / Render.com
1. Push your repository to GitHub.
2. Create a new service on **Render** or **Railway**.
3. Set the build command:
   ```bash
   pip install -r backend/requirements.txt
   ```
4. Set the start command:
   ```bash
   python backend/run.py
   ```
5. Add your environment variables from `.env` in the platform settings.
6. Deploy! The frontend dynamically adapts to the host URL without any code modifications.

### Option 2: Docker Container
Build and run the containerized application on any cloud host (AWS ECS, GCP Cloud Run, DigitalOcean, Azure):
```bash
docker build -t placement-tracker .
docker run -p 8080:8080 --env-file .env placement-tracker
```

---

## Project Structure

```
placement-tracker/
├── backend/                          # Python FastAPI backend
│   ├── app/
│   │   ├── routers/                  # API endpoints
│   │   │   ├── auth.py               # Register, login, logout/revocation, reset-password
│   │   │   ├── academic_years.py     # Multi-year & branch governance
│   │   │   ├── exam.py               # Exam Section marks ledger & CSV bulk verification
│   │   │   ├── internships.py        # Opportunities, matching ratio, eligibility filter
│   │   │   ├── applications.py       # Apply, student applications, status updates, stats
│   │   │   ├── profile.py            # Profile details, PDF resume parsing, Career Track
│   │   │   ├── resume.py             # Automated College Placement Dossier PDF generator
│   │   │   ├── skills.py             # Skill quiz verification & history
│   │   │   ├── assessments.py        # Aptitude, coding, & soft-skill scorecards
│   │   │   ├── training.py           # Pre-placement training modules & attendance
│   │   │   ├── visits.py             # Industry visits & event logging
│   │   │   ├── companies.py          # Corporate partner CRM & placement drives
│   │   │   ├── notifications.py      # In-app student notifications feed
│   │   │   ├── ai.py                 # Gemini quiz generation & 30-day gap roadmaps
│   │   │   └── admin.py              # Leaderboard rankings, cohorts, filters, user admin
│   │   ├── services/                 # Business logic services
│   │   │   ├── ai_service.py         # Gemini AI & offline 17-domain question bank
│   │   │   ├── eligibility_service.py# 3-gate eligibility engine, PRI, notifications
│   │   │   ├── pdf_service.py        # ReportLab PDF dossier generator
│   │   │   ├── rate_limit.py         # In-memory sliding-window rate limiter
│   │   │   ├── storage_service.py    # Local disk PDF storage manager
│   │   │   └── email_service.py      # SMTP password reset mailer
│   │   ├── auth.py                   # JWT security, revocation & BCrypt utilities
│   │   ├── config.py                 # Environment, security checks & URL parser
│   │   ├── database.py               # MySQL health-checked pooling & normalization
│   │   ├── init_db.py                # Database self-bootstrapping & seeder
│   │   └── main.py                   # FastAPI app, /api/health, static routes, CORS
│   ├── run.py                        # Server launch script
│   └── requirements.txt              # Python package dependencies
├── public/                           # Static Frontend UI
│   ├── css/                          # Custom design stylesheets
│   ├── js/                           # Frontend controllers (auth, dashboard, exam, admin, config)
│   ├── index.html                    # Student, Exam Section & Admin Login
│   ├── register.html                 # Student Registration
│   ├── dashboard.html                # Student Portal (Eligibility, Quiz, Notifications)
│   ├── exam.html                     # Exam Section Portal (Official Marks & Track Gate)
│   ├── admin.html                    # T&P Officer Portal (Rankings, Drives, User Admin)
│   └── reset-password.html           # Password Recovery
├── mysql_setup.sql                   # Complete MySQL 8.x DDL & seed script
├── run.bat                           # Super-smart Windows launcher
├── run.sh                            # macOS/Linux launcher
├── Dockerfile                        # Multi-arch Docker container specification
├── docker-compose.yml                # Docker Compose setup
├── Documentation.html                # Interactive User & Officer Guide
├── Placement_Tracker_Documentation.pdf # Enterprise PDF Documentation
└── README.md                         # This file
```

---

## Default Credentials

* **Student Demo Account**: Register a new student via `register.html` or use an existing student login.
* **Administrator (T&P Officer) Account**:
  * Email: `admin@placementtracker.com`
  * Password: `Admin@123`
* **Exam Section Officer Account**:
  * Email: `exam@placementtracker.com`
  * Password: `Exam@123`
* *(Note: Set `DISABLE_DEFAULT_USER_SEED=true` and `STRICT_SECURITY=true` with a custom `JWT_SECRET` in production.)*
* **Health Check & Interactive API Docs**: `GET /api/health`, `http://localhost:3000/docs` (Swagger UI), or `http://localhost:3000/redoc`.
