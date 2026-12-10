import os
import json
import logging
from pathlib import Path
import bcrypt
from app.database import get_db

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
        "required_skills": ["Python", "Algorithms", "Data Structures", "PostgreSQL", "Docker"],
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
        "required_skills": ["Python", "REST API", "PostgreSQL", "Microservices", "Git"],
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


def ensure_year_defaults(cur, year_id: str):
    """Ensure default placement policy and assessment rubrics exist for an academic year."""
    cur.execute("""
        INSERT INTO public.placement_policies (academic_year_id)
        VALUES (%s)
        ON CONFLICT (academic_year_id) DO NOTHING;
    """, (year_id,))

    for a_type in ("Mock Interview", "Post-Training Interview Test"):
        cur.execute("""
            INSERT INTO public.assessment_rubrics (academic_year_id, assessment_type, parameters, qualifying_pct)
            VALUES (%s, %s, %s::jsonb, 60.00)
            ON CONFLICT (academic_year_id, assessment_type) DO NOTHING;
        """, (year_id, a_type, json.dumps(DEFAULT_RUBRIC_PARAMETERS)))


def auto_init_database():
    """
    Idempotently initializes and migrates schema, seeds master data, default accounts,
    default academic year + policies/rubrics, and backfills legacy records.
    """
    try:
        with get_db() as cur:
            # 1) Always run idempotent supabase_setup.sql when core or upgraded tables are missing
            cur.execute("""
                SELECT
                    EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='users') AS has_users,
                    EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='audit_logs') AS has_audit,
                    EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='quiz_sessions') AS has_quiz_sessions,
                    EXISTS (SELECT FROM information_schema.tables WHERE table_schema='public' AND table_name='notifications') AS has_notifications;
            """)
            check = cur.fetchone()
            needs_sql = not (check["has_users"] and check["has_audit"] and check["has_quiz_sessions"] and check["has_notifications"])

            if needs_sql:
                root_dir = Path(__file__).resolve().parent.parent.parent
                sql_path = root_dir / "supabase_setup.sql"
                if not sql_path.exists():
                    sql_path = Path.cwd() / "supabase_setup.sql"

                if sql_path.exists():
                    logger.info("Executing %s to bootstrap/upgrade PostgreSQL database...", sql_path)
                    sql_content = sql_path.read_text(encoding="utf-8")
                    cur.execute(sql_content)
                    logger.info("Database schema and seed data successfully applied.")
                else:
                    logger.warning("supabase_setup.sql not found at %s", sql_path)

            # 2) Ensure default Academic Year exists & exactly one is active
            cur.execute("SELECT id FROM public.academic_years WHERE is_active = TRUE LIMIT 1;")
            active_year = cur.fetchone()
            if not active_year:
                cur.execute("SELECT id FROM public.academic_years ORDER BY created_at DESC LIMIT 1;")
                existing_year = cur.fetchone()
                if existing_year:
                    active_year_id = str(existing_year["id"])
                    cur.execute("UPDATE public.academic_years SET is_active = TRUE WHERE id = %s;", (active_year_id,))
                else:
                    cur.execute("""
                        INSERT INTO public.academic_years (label, start_date, end_date, is_active)
                        VALUES ('2026-27', '2026-06-01', '2027-05-31', TRUE)
                        RETURNING id;
                    """)
                    active_year_id = str(cur.fetchone()["id"])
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
                cur.execute("SELECT id FROM public.users WHERE lower(email) = %s;", (admin_email,))
                if not cur.fetchone():
                    admin_pw_hash = bcrypt.hashpw(admin_pass.encode("utf-8"), bcrypt.gensalt(10)).decode("utf-8")
                    cur.execute("""
                        INSERT INTO public.users
                        (full_name, email, password_hash, role, college_verified, must_change_password, skills, verified_skills)
                        VALUES (%s, %s, %s, 'admin', TRUE, %s, %s, %s)
                        ON CONFLICT (email) DO NOTHING;
                    """, ("Placement Officer", admin_email, admin_pw_hash, is_prod and admin_pass == "Admin@123", [], []))
                    logger.info("Created default admin account (%s)", admin_email)

                exam_email = os.getenv("DEFAULT_EXAM_EMAIL", "exam@placementtracker.com").strip().lower()
                exam_pass = os.getenv("DEFAULT_EXAM_PASSWORD", "Exam@123")
                cur.execute("SELECT id FROM public.users WHERE lower(email) = %s;", (exam_email,))
                if not cur.fetchone():
                    exam_pw_hash = bcrypt.hashpw(exam_pass.encode("utf-8"), bcrypt.gensalt(10)).decode("utf-8")
                    cur.execute("""
                        INSERT INTO public.users
                        (full_name, email, password_hash, role, college_verified, must_change_password, skills, verified_skills)
                        VALUES (%s, %s, %s, 'exam_section', TRUE, %s, %s, %s)
                        ON CONFLICT (email) DO NOTHING;
                    """, ("Exam Section Officer", exam_email, exam_pw_hash, is_prod and exam_pass == "Exam@123", [], []))
                    logger.info("Created default exam_section account (%s)", exam_email)

            # 4) Seed sample internships if empty & link to companies + active year
            cur.execute("SELECT COUNT(*) AS cnt FROM public.internships;")
            if cur.fetchone()["cnt"] == 0:
                logger.info("Seeding %d initial job postings...", len(SAMPLE_INTERNSHIPS))
                for job in SAMPLE_INTERNSHIPS:
                    cur.execute("""
                        INSERT INTO public.companies (name, location, relationship_status)
                        VALUES (%s, %s, 'Active')
                        ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                        RETURNING id;
                    """, (job["company_name"], job["location"]))
                    comp_id = str(cur.fetchone()["id"])

                    cur.execute("""
                        INSERT INTO public.internships (
                            company_name, company_id, academic_year_id, role_title, description,
                            stipend, package_lpa, duration, mode, type, location, required_skills,
                            deadline, min_aggregate_pct, max_active_atkt
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """, (
                        job["company_name"], comp_id, active_year_id, job["role_title"],
                        job["description"], job["stipend"], job["package_lpa"], job["duration"],
                        job["mode"], job["type"], job["location"], job["required_skills"],
                        job["deadline"], job["min_aggregate_pct"], job["max_active_atkt"]
                    ))
            else:
                # Backfill academic_year_id on legacy internships
                cur.execute("""
                    UPDATE public.internships
                    SET academic_year_id = %s
                    WHERE academic_year_id IS NULL;
                """, (active_year_id,))

            # 5) Backfill legacy student accounts into active academic year if missing
            cur.execute("SELECT id FROM public.branches ORDER BY code ASC LIMIT 1;")
            default_branch = cur.fetchone()
            default_branch_id = str(default_branch["id"]) if default_branch else None

            cur.execute("""
                SELECT u.id, u.batch_year, u.cgpa, u.college_verified, u.department
                FROM public.users u
                LEFT JOIN public.student_academic_records sar
                    ON sar.user_id = u.id AND sar.academic_year_id = %s
                WHERE u.role = 'student' AND sar.id IS NULL;
            """, (active_year_id,))
            orphan_students = cur.fetchall()
            for stu in orphan_students:
                stu_branch_id = default_branch_id
                if stu.get("department"):
                    cur.execute("""
                        SELECT id FROM public.branches
                        WHERE lower(code) = lower(%s) OR lower(name) = lower(%s)
                        LIMIT 1;
                    """, (stu["department"], stu["department"]))
                    b_row = cur.fetchone()
                    if b_row:
                        stu_branch_id = str(b_row["id"])
                ver_status = "Verified" if stu.get("college_verified") else "Pending"
                cur.execute("""
                    INSERT INTO public.student_academic_records (
                        user_id, academic_year_id, branch_id, study_year, is_dse,
                        batch_year, cgpa, verification_status, marks_locked
                    )
                    VALUES (%s, %s, %s, 4, FALSE, %s, %s, %s, %s)
                    ON CONFLICT (user_id, academic_year_id) DO NOTHING;
                """, (
                    str(stu["id"]), active_year_id, stu_branch_id,
                    stu.get("batch_year") or None, stu.get("cgpa"),
                    ver_status, bool(stu.get("college_verified"))
                ))

    except Exception as e:
        logger.error("Error during auto database initialization: %s", e)
