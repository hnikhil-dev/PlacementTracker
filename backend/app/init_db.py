import os
import json
import uuid
import logging
from pathlib import Path
import bcrypt
import pymysql
from app.config import DB_NAME
from app.database import get_db, to_json

logger = logging.getLogger("placement-tracker.init_db")

DEFAULT_RUBRIC_PARAMETERS = [
    {"key": "technical", "label": "Technical Knowledge", "max_marks": 25},
    {"key": "communication", "label": "Communication", "max_marks": 25},
    {"key": "grooming", "label": "Grooming & Presentation", "max_marks": 25},
    {"key": "confidence", "label": "Confidence & Attitude", "max_marks": 25},
]

SAMPLE_INTERNSHIPS = [
    {
        "company_name": "Google",
        "role_title": "Software Engineering Intern",
        "description": "Join Google's core engineering team to build high-scale distributed systems and user-facing features.",
        "stipend": "₹1,25,000 / month",
        "package_lpa": 15.0,
        "duration": "6 Months",
        "mode": "Hybrid",
        "type": "Internship",
        "location": "Bengaluru, Karnataka",
        "required_skills": ["Python", "Algorithms", "Data Structures", "MySQL", "Docker"],
        "deadline": "2026-12-31",
        "min_aggregate_pct": 65.0,
        "max_active_atkt": 0,
    },
    {
        "company_name": "Microsoft",
        "role_title": "Cloud & DevOps Intern",
        "description": "Collaborate with Azure engineering teams to design resilient cloud architecture and CI/CD automation pipelines.",
        "stipend": "₹1,10,000 / month",
        "package_lpa": 13.2,
        "duration": "6 Months",
        "mode": "Remote",
        "type": "Internship",
        "location": "Hyderabad, Telangana",
        "required_skills": ["Azure", "Docker", "Kubernetes", "CI/CD", "Linux", "Python"],
        "deadline": "2026-12-31",
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
    },
    {
        "company_name": "Amazon",
        "role_title": "Backend Developer Intern",
        "description": "Work on AWS retail and payments services, optimizing low-latency microservices handling millions of transactions.",
        "stipend": "₹1,00,000 / month",
        "package_lpa": 12.0,
        "duration": "3 Months",
        "mode": "On-site",
        "type": "Internship",
        "location": "Bengaluru, Karnataka",
        "required_skills": ["Python", "REST API", "MySQL", "Microservices", "Git"],
        "deadline": "2026-12-31",
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
    },
    {
        "company_name": "Meta",
        "role_title": "Frontend Software Engineer Intern",
        "description": "Design modern, responsive user interfaces and performant client web applications using React and TypeScript.",
        "stipend": "₹95,000 / month",
        "package_lpa": 11.4,
        "duration": "6 Months",
        "mode": "Hybrid",
        "type": "Internship",
        "location": "Gurugram, Haryana",
        "required_skills": ["React", "JavaScript", "TypeScript", "HTML", "CSS"],
        "deadline": "2026-12-31",
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
    },
    {
        "company_name": "TCS Research",
        "role_title": "AI & Data Science Intern",
        "description": "Develop predictive machine learning models and data pipelines for enterprise analytics and generative AI use cases.",
        "stipend": "₹45,000 / month",
        "package_lpa": 7.0,
        "duration": "6 Months",
        "mode": "On-site",
        "type": "Full-time",
        "location": "Pune, Maharashtra",
        "required_skills": ["Python", "Machine Learning", "Pandas", "NumPy", "Data Analysis"],
        "deadline": "2026-12-31",
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
    }
]


def _split_mysql_statements(sql_text: str) -> list[str]:
    """
    Split a MySQL script containing DELIMITER $$ blocks (triggers) and standard ';' statements
    into individual executable statements.
    """
    statements: list[str] = []
    delimiter = ";"
    buf: list[str] = []

    for raw_line in sql_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("--") or stripped == "":
            continue
        if stripped.upper().startswith("DELIMITER "):
            if buf:
                chunk = "\n".join(buf).strip()
                if chunk:
                    statements.append(chunk)
                buf = []
            delimiter = stripped.split(None, 1)[1].strip()
            continue

        buf.append(raw_line)
        joined = "\n".join(buf)
        if delimiter != ";" and joined.rstrip().endswith(delimiter):
            stmt = joined.rstrip()[:-len(delimiter)].strip()
            if stmt:
                statements.append(stmt)
            buf = []
        elif delimiter == ";" and stripped.endswith(";"):
            stmt = joined.rstrip()[:-1].strip()
            if stmt:
                statements.append(stmt)
            buf = []

    if buf:
        tail = "\n".join(buf).strip()
        if tail.endswith(delimiter):
            tail = tail[:-len(delimiter)].strip()
        if tail:
            statements.append(tail)
    return statements


def ensure_year_defaults(cur, year_id: str):
    """Ensure default placement policy and assessment rubrics exist for an academic year."""
    cur.execute("""
        INSERT IGNORE INTO placement_policies (id, academic_year_id)
        VALUES (%s, %s);
    """, (str(uuid.uuid4()), year_id))

    for a_type in ("Mock Interview", "Post-Training Interview Test"):
        cur.execute("""
            INSERT IGNORE INTO assessment_rubrics (id, academic_year_id, assessment_type, parameters, qualifying_pct)
            VALUES (%s, %s, %s, %s, 60.00);
        """, (str(uuid.uuid4()), year_id, a_type, json.dumps(DEFAULT_RUBRIC_PARAMETERS)))


def auto_init_database():
    """
    Idempotently initializes and migrates MySQL schema, seeds master data, default accounts,
    default academic year + policies/rubrics, and backfills legacy records.
    """
    try:
        with get_db() as cur:
            cur.execute("""
                SELECT
                    SUM(CASE WHEN table_name = 'users' THEN 1 ELSE 0 END) AS has_users,
                    SUM(CASE WHEN table_name = 'audit_logs' THEN 1 ELSE 0 END) AS has_audit,
                    SUM(CASE WHEN table_name = 'quiz_sessions' THEN 1 ELSE 0 END) AS has_quiz_sessions,
                    SUM(CASE WHEN table_name = 'notifications' THEN 1 ELSE 0 END) AS has_notifications
                FROM information_schema.tables
                WHERE table_schema = %s;
            """, (DB_NAME,))
            check = cur.fetchone() or {}
            needs_sql = not (
                int(check.get("has_users") or 0) > 0
                and int(check.get("has_audit") or 0) > 0
                and int(check.get("has_quiz_sessions") or 0) > 0
                and int(check.get("has_notifications") or 0) > 0
            )

            if needs_sql:
                root_dir = Path(__file__).resolve().parent.parent.parent
                sql_path = root_dir / "mysql_setup.sql"
                if not sql_path.exists():
                    sql_path = Path.cwd() / "mysql_setup.sql"

                if sql_path.exists():
                    logger.info("Executing %s to bootstrap/upgrade local MySQL database...", sql_path)
                    sql_content = sql_path.read_text(encoding="utf-8")
                    for stmt in _split_mysql_statements(sql_content):
                        try:
                            cur.execute(stmt)
                        except pymysql.MySQLError as sql_err:
                            err_code = sql_err.args[0] if sql_err.args else None
                            is_trigger_stmt = "TRIGGER" in stmt.upper()
                            if is_trigger_stmt and err_code in (1419, 1227):
                                logger.warning(
                                    "Skipping DB trigger (%s); app-level transaction guards remain active. "
                                    "To enable DB triggers, run: SET GLOBAL log_bin_trust_function_creators = 1;",
                                    sql_err,
                                )
                                continue
                            raise
                    logger.info("MySQL schema and seed data successfully applied.")
                else:
                    logger.warning("mysql_setup.sql not found at %s", sql_path)

            # 2) Ensure default Academic Year exists & exactly one is active
            cur.execute("SELECT id FROM academic_years WHERE is_active = TRUE LIMIT 1;")
            active_year = cur.fetchone()
            if not active_year:
                cur.execute("SELECT id FROM academic_years ORDER BY created_at DESC LIMIT 1;")
                existing_year = cur.fetchone()
                if existing_year:
                    active_year_id = str(existing_year["id"])
                    cur.execute("UPDATE academic_years SET is_active = TRUE WHERE id = %s;", (active_year_id,))
                else:
                    active_year_id = str(uuid.uuid4())
                    cur.execute("""
                        INSERT INTO academic_years (id, label, start_date, end_date, is_active)
                        VALUES (%s, '2026-27', '2026-06-01', '2027-05-31', TRUE);
                    """, (active_year_id,))
                    logger.info("Seeded default active Academic Year: 2026-27")
            else:
                active_year_id = str(active_year["id"])

            ensure_year_defaults(cur, active_year_id)

            # 3) Ensure default admin & exam_section accounts exist (unless disabled)
            disable_seed = os.getenv("DISABLE_DEFAULT_USER_SEED", "false").strip().lower() in ("1", "true", "yes")
            if not disable_seed:
                is_prod = os.getenv("ENVIRONMENT", "development").strip().lower() == "production"
                admin_email = os.getenv("DEFAULT_ADMIN_EMAIL", "admin@placementtracker.com").strip().lower()
                admin_pass = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@123")
                cur.execute("SELECT id FROM users WHERE LOWER(email) = %s;", (admin_email,))
                if not cur.fetchone():
                    admin_pw_hash = bcrypt.hashpw(admin_pass.encode("utf-8"), bcrypt.gensalt(10)).decode("utf-8")
                    cur.execute("""
                        INSERT IGNORE INTO users
                        (id, full_name, email, password_hash, role, college_verified, must_change_password, skills, verified_skills)
                        VALUES (%s, %s, %s, %s, 'admin', TRUE, %s, %s, %s);
                    """, (
                        str(uuid.uuid4()), "Placement Officer", admin_email, admin_pw_hash,
                        is_prod and admin_pass == "Admin@123", to_json([]), to_json([])
                    ))
                    logger.info("Created default admin account (%s)", admin_email)

                exam_email = os.getenv("DEFAULT_EXAM_EMAIL", "exam@placementtracker.com").strip().lower()
                exam_pass = os.getenv("DEFAULT_EXAM_PASSWORD", "Exam@123")
                cur.execute("SELECT id FROM users WHERE LOWER(email) = %s;", (exam_email,))
                if not cur.fetchone():
                    exam_pw_hash = bcrypt.hashpw(exam_pass.encode("utf-8"), bcrypt.gensalt(10)).decode("utf-8")
                    cur.execute("""
                        INSERT IGNORE INTO users
                        (id, full_name, email, password_hash, role, college_verified, must_change_password, skills, verified_skills)
                        VALUES (%s, %s, %s, %s, 'exam_section', TRUE, %s, %s, %s);
                    """, (
                        str(uuid.uuid4()), "Exam Section Officer", exam_email, exam_pw_hash,
                        is_prod and exam_pass == "Exam@123", to_json([]), to_json([])
                    ))
                    logger.info("Created default exam_section account (%s)", exam_email)

            # 4) Seed sample internships if empty & link to companies + active year
            cur.execute("SELECT COUNT(*) AS cnt FROM internships;")
            if int(cur.fetchone()["cnt"] or 0) == 0:
                logger.info("Seeding %d initial job postings...", len(SAMPLE_INTERNSHIPS))
                for job in SAMPLE_INTERNSHIPS:
                    cur.execute("SELECT id FROM companies WHERE LOWER(name) = LOWER(%s) LIMIT 1;", (job["company_name"],))
                    comp_row = cur.fetchone()
                    if comp_row:
                        comp_id = str(comp_row["id"])
                    else:
                        comp_id = str(uuid.uuid4())
                        cur.execute("""
                            INSERT INTO companies (id, name, location, relationship_status)
                            VALUES (%s, %s, %s, 'Active');
                        """, (comp_id, job["company_name"], job["location"]))

                    cur.execute("""
                        INSERT INTO internships (
                            id, company_name, company_id, academic_year_id, role_title, description,
                            stipend, package_lpa, duration, mode, type, location, required_skills,
                            deadline, min_aggregate_pct, max_active_atkt
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """, (
                        str(uuid.uuid4()), job["company_name"], comp_id, active_year_id, job["role_title"],
                        job["description"], job["stipend"], job["package_lpa"], job["duration"],
                        job["mode"], job["type"], job["location"], to_json(job["required_skills"]),
                        job["deadline"], job["min_aggregate_pct"], job["max_active_atkt"]
                    ))
            else:
                cur.execute("""
                    UPDATE internships
                    SET academic_year_id = %s
                    WHERE academic_year_id IS NULL;
                """, (active_year_id,))

            # Upgrade existing installations without replaying the base schema or triggers.
            for schema in ("placements.sql", "higher_studies.sql", "alumni.sql", "calendar.sql"):
                sql = Path(__file__).with_name(schema).read_text(encoding="utf-8")
                for statement in _split_mysql_statements(sql):
                    cur.execute(statement)

            # 5) Backfill legacy student accounts into active academic year if missing
            cur.execute("SELECT id FROM branches ORDER BY code ASC LIMIT 1;")
            default_branch = cur.fetchone()
            default_branch_id = str(default_branch["id"]) if default_branch else None

            cur.execute("""
                SELECT u.id, u.batch_year, u.cgpa, u.college_verified, u.department
                FROM users u
                LEFT JOIN student_academic_records sar
                    ON sar.user_id = u.id AND sar.academic_year_id = %s
                WHERE u.role = 'student' AND sar.id IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM student_academic_records graduated
                      WHERE graduated.user_id = u.id AND graduated.is_graduated = TRUE
                  );
            """, (active_year_id,))
            orphan_students = cur.fetchall()
            for stu in orphan_students:
                stu_branch_id = default_branch_id
                if stu.get("department"):
                    cur.execute("""
                        SELECT id FROM branches
                        WHERE LOWER(code) = LOWER(%s) OR LOWER(name) = LOWER(%s)
                        LIMIT 1;
                    """, (stu["department"], stu["department"]))
                    b_row = cur.fetchone()
                    if b_row:
                        stu_branch_id = str(b_row["id"])
                ver_status = "Verified" if stu.get("college_verified") else "Pending"
                cur.execute("""
                    INSERT IGNORE INTO student_academic_records (
                        id, user_id, academic_year_id, branch_id, study_year, is_dse,
                        batch_year, cgpa, verification_status, marks_locked
                    )
                    VALUES (%s, %s, %s, %s, 4, FALSE, %s, %s, %s, %s);
                """, (
                    str(uuid.uuid4()), str(stu["id"]), active_year_id, stu_branch_id,
                    stu.get("batch_year") or None, stu.get("cgpa"),
                    ver_status, bool(stu.get("college_verified"))
                ))

    except Exception as e:
        logger.error("Error during auto database initialization: %s", e)
