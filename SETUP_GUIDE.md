# Complete Setup & Client Handover Guide
### Smart Student Placement Tracker (FastAPI + Local MySQL)

Welcome! This guide explains **everything** needed to set up and run the Smart Placement Tracker locally on your college server or workstation with **zero cloud database dependencies**.

---

## Quick Summary

If you are on Linux/macOS (`./run.sh`) or Windows (`run.bat`):
1. Ensure **MySQL 8.x** is installed and running locally with a `placement_tracker` database.
2. Configure your local MySQL credentials in `.env` (or copy `.env.example` to `.env`).
3. Run `./run.sh` (Linux/macOS) or double-click `run.bat` (Windows).
4. The launcher creates `.venv`, installs dependencies, runs `mysql_setup.sql` automatically, seeds 150+ skills, default branches, active academic year `2026-27`, and default officer accounts, and opens the portal at `http://localhost:8080/index.html`.

---

## Step-by-Step Local Setup Guide

### Step 1: Install Local MySQL 8.x

#### Ubuntu / Debian Linux
```bash
sudo apt update && sudo apt install -y mysql-server
sudo systemctl enable --now mysql
```

#### Windows / macOS
Install MySQL Community Server 8.x from the official MySQL installer or `brew install mysql` on macOS, and ensure the `mysql` service is running on port `3306`.

---

### Step 2: Create the Local Database & App User

Run this once in your MySQL root prompt (`sudo mysql` on Linux):

```sql
CREATE DATABASE IF NOT EXISTS placement_tracker
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'placement_user'@'localhost' IDENTIFIED BY '<your-mysql-password>';
GRANT ALL PRIVILEGES ON placement_tracker.* TO 'placement_user'@'localhost';
FLUSH PRIVILEGES;
```

*(Change `'<your-mysql-password>'` to your preferred institutional password.)*

---

### Step 3: Configure the `.env` File

Copy `.env.example` to `.env` and fill in your local MySQL settings:

```ini
PORT=8080
ENVIRONMENT=production

DB_HOST=localhost
DB_PORT=3306
DB_NAME=placement_tracker
DB_USER=placement_user
DB_PASS=<your-mysql-password>
DB_CHARSET=utf8mb4

LOCAL_STORAGE_DIR=uploads/resumes

JWT_SECRET=placement_tracker_jwt_super_secure_random_production_key_2026_xyz987

# Optional: leave blank for 100% offline 17-subject quiz bank
GEMINI_API_KEY=
```

---

### Step 4: Launch the Application

#### On Linux / macOS:
```bash
chmod +x run.sh
./run.sh
```

#### On Windows:
Double-click `run.bat`.

What happens automatically:
1. Creates an isolated Python virtual environment (`.venv`).
2. Installs packages from `backend/requirements.txt` (`FastAPI`, `Uvicorn`, `PyMySQL`, `ReportLab`, etc.).
3. Connects to local MySQL and runs `mysql_setup.sql` to create all 21 tables, indexes, branches, and 150+ skills.
4. Creates default `admin` and `exam_section` accounts and seeds initial placement drives.
5. Stores uploaded PDFs locally under `uploads/resumes/` (served at `/uploads/resumes/...`).

---

## Default Login Credentials

- **T&P Officer (Admin Portal):** `http://localhost:8080/admin.html` — `admin@placementtracker.com` / `Admin@123`
- **Exam Section Portal:** `http://localhost:8080/exam.html` — `exam@placementtracker.com` / `Exam@123`
- **Student Portal:** Register via `http://localhost:8080/register.html`

> Change default officer passwords immediately after first login in production.

---

## Troubleshooting

- **MySQL Connection Refused:** Verify `sudo systemctl status mysql` is `active` and `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASS`, and `DB_NAME` match `.env`.
- **Port Already in Use:** Change `PORT=8080` in `.env` to any free port (e.g., `3000` or `8000`) and restart.
- **Offline Operation:** Leaving `GEMINI_API_KEY` and `EMAIL_*` blank is fully supported; quizzes automatically use the built-in 17-subject question bank.
