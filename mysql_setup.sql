-- Placement Tracker - Unified Enterprise Local MySQL 8.x Bootstrap & Migration SQL
-- Covers: Academic Years, Branches, Student Academic Records, Exam Section,
-- Placement Policies, Companies & Comms, Drives, Applications (+ 2-offer triggers),
-- Student Resumes, Assessment Rubrics & Records, Training, Industrial Visits,
-- Quiz Sessions, Audit Logs, Notifications, and Master Skills.
-- Safe to re-run (idempotent).

SET NAMES utf8mb4;
SET time_zone = '+00:00';

-- ============================================================================
-- 1) USERS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS users (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    full_name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT,
    password TEXT,
    role VARCHAR(50) NOT NULL DEFAULT 'student',
    resume_link TEXT,
    skills JSON NOT NULL DEFAULT (JSON_ARRAY()),
    verified_skills JSON NOT NULL DEFAULT (JSON_ARRAY()),
    batch_year INT DEFAULT 0,
    department VARCHAR(120),
    cgpa DECIMAL(4,2),
    college_verified BOOLEAN NOT NULL DEFAULT FALSE,
    reset_token VARCHAR(255),
    reset_token_expiry DATETIME(6),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    token_version INT NOT NULL DEFAULT 1,
    must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT users_role_check CHECK (role IN ('student', 'admin', 'exam_section')),
    INDEX idx_users_email (email),
    INDEX idx_users_role (role),
    INDEX idx_users_college_verified (college_verified)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 2) ACADEMIC YEARS & BRANCHES
-- ============================================================================
CREATE TABLE IF NOT EXISTS academic_years (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    label VARCHAR(30) NOT NULL UNIQUE,
    start_date DATE,
    end_date DATE,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    active_guard TINYINT GENERATED ALWAYS AS (IF(is_active, 1, NULL)) STORED UNIQUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS branches (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    code VARCHAR(20) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 3) STUDENT ACADEMIC RECORDS (1 row per student per academic_year_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS student_academic_records (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL,
    academic_year_id CHAR(36) NOT NULL,
    branch_id CHAR(36),
    study_year INT NOT NULL,
    is_dse BOOLEAN NOT NULL DEFAULT FALSE,
    batch_year INT,
    roll_number VARCHAR(50),
    tenth_pct DECIMAL(5,2),
    twelfth_pct DECIMAL(5,2),
    diploma_pct DECIMAL(5,2),
    aggregate_pct DECIMAL(5,2),
    cgpa DECIMAL(4,2),
    active_atkt_count INT,
    verification_status VARCHAR(20) NOT NULL DEFAULT 'Pending',
    marks_locked BOOLEAN NOT NULL DEFAULT FALSE,
    exam_remark TEXT,
    verified_by CHAR(36),
    verified_at DATETIME(6),
    career_preference VARCHAR(30) DEFAULT 'Placement',
    is_already_employed BOOLEAN NOT NULL DEFAULT FALSE,
    consent_signed BOOLEAN NOT NULL DEFAULT FALSE,
    consent_signed_at DATETIME(6),
    english_gradation VARCHAR(20),
    expected_companies JSON NOT NULL DEFAULT (JSON_ARRAY()),
    expected_locations JSON NOT NULL DEFAULT (JSON_ARRAY()),
    expected_package_lpa DECIMAL(8,2),
    is_graduated BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_sar_user_year (user_id, academic_year_id),
    CONSTRAINT fk_sar_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_sar_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT fk_sar_branch FOREIGN KEY (branch_id) REFERENCES branches (id) ON DELETE SET NULL,
    CONSTRAINT fk_sar_verified_by FOREIGN KEY (verified_by) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT chk_sar_study_year CHECK (study_year IN (1, 2, 3, 4)),
    CONSTRAINT chk_sar_verif CHECK (verification_status IN ('Pending', 'Verified', 'Rejected')),
    CONSTRAINT chk_sar_pref CHECK (career_preference IN ('Placement', 'Higher Studies', 'Startup', 'Already Employed')),
    CONSTRAINT chk_sar_eng CHECK (english_gradation IS NULL OR english_gradation IN ('Excellent', 'Good', 'Average', 'Poor')),
    INDEX idx_sar_year_branch_study_verif (academic_year_id, branch_id, study_year, verification_status),
    INDEX idx_sar_year_atkt_agg (academic_year_id, active_atkt_count, aggregate_pct)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 4) PLACEMENT POLICIES (1 row per academic_year_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS placement_policies (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36) NOT NULL UNIQUE,
    min_aggregate_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    max_active_atkt INT NOT NULL DEFAULT 0,
    max_offers_per_student INT NOT NULL DEFAULT 2,
    allow_higher_studies BOOLEAN NOT NULL DEFAULT FALSE,
    allow_startup BOOLEAN NOT NULL DEFAULT FALSE,
    require_mock_interview_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_mock_interview_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    require_language_test_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_language_test_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    require_aptitude_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_aptitude_avg_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    waive_unscheduled_training_gate BOOLEAN NOT NULL DEFAULT TRUE,
    aptitude_frequency VARCHAR(30) NOT NULL DEFAULT 'Bi-weekly',
    ranking_weights JSON NOT NULL DEFAULT (JSON_OBJECT(
        'cgpa', 10,
        'verified_skills', 8,
        'mock_interview', 0.4,
        'language_test', 0.2,
        'aptitude_avg', 0.4,
        'offers', 25,
        'shortlisted', 10,
        'applications', 2,
        'college_verified', 5
    )),
    CONSTRAINT fk_policy_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT chk_policy_freq CHECK (aptitude_frequency IN ('Weekly', 'Bi-weekly', 'Monthly', 'Custom'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 5) MASTER SKILLS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS skills (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    INDEX idx_skills_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 6) COMPANIES & COMPANY COMMUNICATIONS
-- ============================================================================
CREATE TABLE IF NOT EXISTS companies (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    name VARCHAR(255) NOT NULL UNIQUE,
    industry VARCHAR(120),
    website TEXT,
    location VARCHAR(255),
    hr_name VARCHAR(150),
    hr_email VARCHAR(255),
    hr_phone VARCHAR(50),
    relationship_status VARCHAR(40) NOT NULL DEFAULT 'Active',
    notes TEXT,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT chk_company_rel CHECK (relationship_status IN ('Prospect', 'Outreach', 'Active', 'MoU Signed', 'On Hold'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 7) INTERNSHIPS / DRIVES TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS internships (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    company_name VARCHAR(255) NOT NULL,
    role_title VARCHAR(255) NOT NULL,
    description TEXT,
    stipend VARCHAR(120),
    duration VARCHAR(120),
    mode VARCHAR(60),
    type VARCHAR(60) NOT NULL DEFAULT 'Internship',
    location VARCHAR(255),
    required_skills JSON NOT NULL DEFAULT (JSON_ARRAY()),
    deadline DATE,
    posted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    academic_year_id CHAR(36),
    company_id CHAR(36),
    min_tenth_pct DECIMAL(5,2),
    min_twelfth_or_diploma_pct DECIMAL(5,2),
    min_aggregate_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    max_active_atkt INT NOT NULL DEFAULT 0,
    allowed_branches JSON NOT NULL DEFAULT (JSON_ARRAY()),
    allowed_study_years JSON NOT NULL DEFAULT (JSON_ARRAY()),
    allow_dse BOOLEAN NOT NULL DEFAULT TRUE,
    allowed_batch_years JSON NOT NULL DEFAULT (JSON_ARRAY()),
    allow_higher_studies_override BOOLEAN,
    allow_startup_override BOOLEAN,
    package_lpa DECIMAL(8,2),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT fk_int_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE SET NULL,
    CONSTRAINT fk_int_company FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE SET NULL,
    INDEX idx_internships_posted_at (posted_at),
    INDEX idx_internships_deadline (deadline),
    INDEX idx_internships_year (academic_year_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS company_communications (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    company_id CHAR(36) NOT NULL,
    academic_year_id CHAR(36) NOT NULL,
    internship_id CHAR(36),
    contacted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    channel VARCHAR(30) NOT NULL,
    contact_person VARCHAR(150),
    subject VARCHAR(255) NOT NULL,
    summary TEXT NOT NULL,
    outcome VARCHAR(120),
    next_followup_date DATE,
    attachment_url TEXT,
    logged_by CHAR(36),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_cc_company FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE,
    CONSTRAINT fk_cc_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT fk_cc_int FOREIGN KEY (internship_id) REFERENCES internships (id) ON DELETE SET NULL,
    CONSTRAINT fk_cc_logged_by FOREIGN KEY (logged_by) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT chk_cc_channel CHECK (channel IN ('Email', 'Phone Call', 'Meeting', 'Campus Visit', 'MoU / Document')),
    INDEX idx_company_comms_company_year (company_id, academic_year_id, contacted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 8) APPLICATIONS TABLE + 2-OFFER TRIGGERS
-- ============================================================================
CREATE TABLE IF NOT EXISTS applications (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL,
    internship_id CHAR(36) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'Applied',
    ai_reason TEXT,
    applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    is_admin_override BOOLEAN NOT NULL DEFAULT FALSE,
    override_reason TEXT,
    applied_by_admin_id CHAR(36),
    resume_snapshot JSON,
    UNIQUE KEY uq_app_user_internship (user_id, internship_id),
    CONSTRAINT fk_app_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_app_internship FOREIGN KEY (internship_id) REFERENCES internships (id) ON DELETE CASCADE,
    CONSTRAINT fk_app_admin FOREIGN KEY (applied_by_admin_id) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT applications_status_check CHECK (status IN ('Applied', 'Shortlisted', 'Offered', 'Rejected', 'Offer Declined / Revoked')),
    INDEX idx_applications_user_id (user_id),
    INDEX idx_applications_internship_id (internship_id),
    INDEX idx_applications_status (status),
    INDEX idx_applications_applied_at (applied_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

DROP TRIGGER IF EXISTS trg_enforce_max_offers_insert;
DROP TRIGGER IF EXISTS trg_enforce_max_offers_update;

DELIMITER $$
CREATE TRIGGER trg_enforce_max_offers_insert
BEFORE INSERT ON applications
FOR EACH ROW
BEGIN
    DECLARE v_year_id CHAR(36);
    DECLARE v_max_offers INT DEFAULT 2;
    DECLARE v_current_offers INT DEFAULT 0;

    IF NEW.status = 'Offered' THEN
        SELECT academic_year_id INTO v_year_id FROM internships WHERE id = NEW.internship_id LIMIT 1;

        IF v_year_id IS NULL THEN
            SELECT COUNT(*) INTO v_current_offers
            FROM applications
            WHERE user_id = NEW.user_id AND status = 'Offered' AND id <> NEW.id;
            SET v_max_offers = 2;
        ELSE
            SELECT COALESCE(MAX(pp.max_offers_per_student), 2) INTO v_max_offers
            FROM placement_policies pp
            WHERE pp.academic_year_id = v_year_id;

            SELECT COUNT(*) INTO v_current_offers
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE a.user_id = NEW.user_id
              AND i.academic_year_id = v_year_id
              AND a.status = 'Offered'
              AND a.id <> NEW.id;
        END IF;

        IF v_current_offers >= v_max_offers THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Student has already reached the maximum offer limit for this academic year.';
        END IF;
    END IF;
END$$

CREATE TRIGGER trg_enforce_max_offers_update
BEFORE UPDATE ON applications
FOR EACH ROW
BEGIN
    DECLARE v_year_id CHAR(36);
    DECLARE v_max_offers INT DEFAULT 2;
    DECLARE v_current_offers INT DEFAULT 0;

    IF NEW.status = 'Offered' THEN
        SELECT academic_year_id INTO v_year_id FROM internships WHERE id = NEW.internship_id LIMIT 1;

        IF v_year_id IS NULL THEN
            SELECT COUNT(*) INTO v_current_offers
            FROM applications
            WHERE user_id = NEW.user_id AND status = 'Offered' AND id <> NEW.id;
            SET v_max_offers = 2;
        ELSE
            SELECT COALESCE(MAX(pp.max_offers_per_student), 2) INTO v_max_offers
            FROM placement_policies pp
            WHERE pp.academic_year_id = v_year_id;

            SELECT COUNT(*) INTO v_current_offers
            FROM applications a
            JOIN internships i ON i.id = a.internship_id
            WHERE a.user_id = NEW.user_id
              AND i.academic_year_id = v_year_id
              AND a.status = 'Offered'
              AND a.id <> NEW.id;
        END IF;

        IF v_current_offers >= v_max_offers THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Student has already reached the maximum offer limit for this academic year.';
        END IF;
    END IF;
END$$
DELIMITER ;

-- ============================================================================
-- 9) QUIZ ATTEMPTS & SERVER-SIDE QUIZ SESSIONS
-- ============================================================================
CREATE TABLE IF NOT EXISTS quiz_attempts (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL,
    skill_name VARCHAR(120) NOT NULL,
    score INT NOT NULL,
    passed BOOLEAN NOT NULL DEFAULT FALSE,
    attempted_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_qa_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    INDEX idx_quiz_attempts_user_id (user_id),
    INDEX idx_quiz_attempts_created_at (attempted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS quiz_sessions (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL,
    skill_name VARCHAR(120) NOT NULL,
    questions JSON NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    expires_at DATETIME(6) NOT NULL,
    submitted BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT fk_qs_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    INDEX idx_quiz_sessions_user (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 10) STUDENT RESUMES (In-Portal Resume Builder)
-- ============================================================================
CREATE TABLE IF NOT EXISTS student_resumes (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL UNIQUE,
    headline VARCHAR(180),
    career_objective TEXT,
    phone VARCHAR(30),
    linkedin_url TEXT,
    github_url TEXT,
    portfolio_url TEXT,
    projects JSON NOT NULL DEFAULT (JSON_ARRAY()),
    experience JSON NOT NULL DEFAULT (JSON_ARRAY()),
    certifications JSON NOT NULL DEFAULT (JSON_ARRAY()),
    achievements JSON NOT NULL DEFAULT (JSON_ARRAY()),
    selected_template VARCHAR(40) NOT NULL DEFAULT 'ats-classic',
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_sr_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 11) ASSESSMENT RUBRICS & RECORDS
-- ============================================================================
CREATE TABLE IF NOT EXISTS assessment_rubrics (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36) NOT NULL,
    assessment_type VARCHAR(40) NOT NULL,
    parameters JSON NOT NULL DEFAULT (JSON_ARRAY(
        JSON_OBJECT('key', 'technical', 'label', 'Technical Knowledge', 'max_marks', 25),
        JSON_OBJECT('key', 'communication', 'label', 'Communication', 'max_marks', 25),
        JSON_OBJECT('key', 'grooming', 'label', 'Grooming & Presentation', 'max_marks', 25),
        JSON_OBJECT('key', 'confidence', 'label', 'Confidence & Attitude', 'max_marks', 25)
    )),
    qualifying_pct DECIMAL(5,2) NOT NULL DEFAULT 60.00,
    UNIQUE KEY uq_rubric_year_type (academic_year_id, assessment_type),
    CONSTRAINT fk_arub_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT chk_arub_type CHECK (assessment_type IN ('Mock Interview', 'Post-Training Interview Test'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS assessment_records (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36) NOT NULL,
    user_id CHAR(36) NOT NULL,
    assessment_type VARCHAR(40) NOT NULL,
    round_label VARCHAR(80),
    parameter_scores JSON NOT NULL DEFAULT (JSON_OBJECT()),
    rubric_snapshot JSON NOT NULL DEFAULT (JSON_ARRAY()),
    score_obtained DECIMAL(6,2) NOT NULL,
    max_score DECIMAL(6,2) NOT NULL DEFAULT 100.00,
    percentage DECIMAL(5,2) GENERATED ALWAYS AS (
        CASE WHEN max_score > 0 THEN ROUND((score_obtained / max_score) * 100, 2) ELSE 0 END
    ) STORED,
    passed BOOLEAN NOT NULL,
    remarks TEXT,
    conducted_on DATE NOT NULL DEFAULT (CURRENT_DATE),
    recorded_by CHAR(36),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_arec_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT fk_arec_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_arec_recorder FOREIGN KEY (recorded_by) REFERENCES users (id) ON DELETE SET NULL,
    CONSTRAINT chk_arec_type CHECK (assessment_type IN ('Mock Interview', 'Language & Soft-Skills', 'Post-Training Interview Test', 'Aptitude Mock Test')),
    INDEX idx_assessment_records_lookup (academic_year_id, user_id, assessment_type, conducted_on)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 12) TRAINING SESSIONS & ENROLLMENTS
-- ============================================================================
CREATE TABLE IF NOT EXISTS training_sessions (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36) NOT NULL,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(40) NOT NULL,
    trainer_name VARCHAR(150),
    schedule_datetime DATETIME(6),
    venue VARCHAR(200),
    description TEXT,
    target_branches JSON NOT NULL DEFAULT (JSON_ARRAY()),
    status VARCHAR(20) NOT NULL DEFAULT 'Scheduled',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_ts_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT chk_ts_cat CHECK (category IN ('Interview & Grooming', 'English & Soft-Skills', 'Aptitude', 'Technical')),
    CONSTRAINT chk_ts_status CHECK (status IN ('Scheduled', 'In Progress', 'Completed', 'Cancelled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS training_enrollments (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    session_id CHAR(36) NOT NULL,
    user_id CHAR(36) NOT NULL,
    assignment_source VARCHAR(20) NOT NULL DEFAULT 'Auto',
    trigger_reason TEXT,
    attendance_status VARCHAR(20) NOT NULL DEFAULT 'Enrolled',
    completion_remarks TEXT,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_te_session_user (session_id, user_id),
    CONSTRAINT fk_te_session FOREIGN KEY (session_id) REFERENCES training_sessions (id) ON DELETE CASCADE,
    CONSTRAINT fk_te_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT chk_te_source CHECK (assignment_source IN ('Auto', 'Admin')),
    CONSTRAINT chk_te_att CHECK (attendance_status IN ('Enrolled', 'Attended', 'Absent', 'Completed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 13) INDUSTRIAL VISITS & REGISTRATIONS + COMPANY NAME SYNC TRIGGER
-- ============================================================================
CREATE TABLE IF NOT EXISTS industrial_visits (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36) NOT NULL,
    company_name VARCHAR(200) NOT NULL,
    company_id CHAR(36),
    industry_domain VARCHAR(120),
    visit_date DATETIME(6) NOT NULL,
    rsvp_deadline DATETIME(6),
    venue VARCHAR(255) NOT NULL,
    coordinator_name VARCHAR(150),
    target_branches JSON NOT NULL DEFAULT (JSON_ARRAY()),
    target_study_years JSON NOT NULL DEFAULT (JSON_ARRAY()),
    max_capacity INT,
    itinerary TEXT,
    post_visit_report TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'Scheduled',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_iv_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE CASCADE,
    CONSTRAINT fk_iv_company FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE SET NULL,
    CONSTRAINT chk_iv_status CHECK (status IN ('Scheduled', 'Completed', 'Cancelled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS visit_registrations (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    visit_id CHAR(36) NOT NULL,
    user_id CHAR(36) NOT NULL,
    rsvp_status VARCHAR(20) NOT NULL DEFAULT 'Registered',
    attendance_status VARCHAR(20) NOT NULL DEFAULT 'Pending',
    feedback TEXT,
    registered_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_vr_visit_user (visit_id, user_id),
    CONSTRAINT fk_vr_visit FOREIGN KEY (visit_id) REFERENCES industrial_visits (id) ON DELETE CASCADE,
    CONSTRAINT fk_vr_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT chk_vr_rsvp CHECK (rsvp_status IN ('Registered', 'Cancelled')),
    CONSTRAINT chk_vr_att CHECK (attendance_status IN ('Pending', 'Present', 'Absent'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

DROP TRIGGER IF EXISTS trg_sync_company_name;

DELIMITER $$
CREATE TRIGGER trg_sync_company_name
AFTER UPDATE ON companies
FOR EACH ROW
BEGIN
    IF NOT (NEW.name <=> OLD.name) THEN
        UPDATE industrial_visits
        SET company_name = NEW.name
        WHERE company_id = NEW.id;

        UPDATE internships
        SET company_name = NEW.name
        WHERE company_id = NEW.id;
    END IF;
END$$
DELIMITER ;

-- ============================================================================
-- 14) AUDIT LOGS & NOTIFICATIONS
-- ============================================================================
CREATE TABLE IF NOT EXISTS audit_logs (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    academic_year_id CHAR(36),
    entity_type VARCHAR(60) NOT NULL,
    entity_id CHAR(36),
    action VARCHAR(60) NOT NULL,
    old_values JSON,
    new_values JSON,
    actor_id CHAR(36),
    reason TEXT,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_al_year FOREIGN KEY (academic_year_id) REFERENCES academic_years (id) ON DELETE SET NULL,
    CONSTRAINT fk_al_actor FOREIGN KEY (actor_id) REFERENCES users (id) ON DELETE SET NULL,
    INDEX idx_audit_logs_entity (entity_type, entity_id, created_at),
    INDEX idx_audit_logs_year (academic_year_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS notifications (
    id CHAR(36) PRIMARY KEY DEFAULT (UUID()),
    user_id CHAR(36) NOT NULL,
    title VARCHAR(180) NOT NULL,
    message TEXT NOT NULL,
    category VARCHAR(40) NOT NULL DEFAULT 'General',
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    INDEX idx_notifications_user_unread (user_id, is_read, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- 15) SEED DATA: DEFAULT BRANCHES & MASTER SKILLS
-- ============================================================================
INSERT IGNORE INTO branches (id, code, name) VALUES
    (UUID(), 'AIML', 'Artificial Intelligence & Machine Learning'),
    (UUID(), 'CIVIL', 'Civil Engineering'),
    (UUID(), 'COMP', 'Computer Engineering'),
    (UUID(), 'EXTC', 'Electronics & Telecommunication'),
    (UUID(), 'CS(IoT)', 'Computer Science & Engineering (IoT)'),
    (UUID(), 'MECH', 'Mechanical Engineering');

INSERT IGNORE INTO skills (name) VALUES
    ('JavaScript'), ('Python'), ('Java'), ('C++'), ('C'), ('C#'), ('TypeScript'),
    ('Go'), ('Rust'), ('Ruby'), ('PHP'), ('Swift'), ('Kotlin'), ('Dart'),
    ('Scala'), ('R'), ('MATLAB'), ('Perl'), ('Shell'), ('Bash'),
    ('HTML'), ('CSS'), ('React'), ('Angular'), ('Vue.js'), ('Node.js'), ('Express.js'),
    ('Django'), ('Flask'), ('Spring Boot'), ('ASP.NET'), ('Laravel'), ('Next.js'),
    ('Nuxt.js'), ('Svelte'), ('jQuery'), ('Bootstrap'), ('Tailwind CSS'), ('SASS'),
    ('LESS'), ('Webpack'), ('Vite'),
    ('React Native'), ('Flutter'), ('Android'), ('iOS'), ('Xamarin'), ('Ionic'),
    ('MySQL'), ('PostgreSQL'), ('MongoDB'), ('SQLite'), ('Redis'), ('Oracle'),
    ('SQL Server'), ('MariaDB'), ('Cassandra'), ('DynamoDB'), ('Firebase'),
    ('Firestore'), ('CouchDB'),
    ('AWS'), ('Azure'), ('Google Cloud'), ('GCP'), ('Docker'), ('Kubernetes'),
    ('Jenkins'), ('CI/CD'), ('Terraform'), ('Ansible'), ('GitHub Actions'),
    ('GitLab CI'), ('CircleCI'), ('Heroku'), ('Vercel'), ('Netlify'), ('DigitalOcean'),
    ('Machine Learning'), ('Deep Learning'), ('TensorFlow'), ('PyTorch'), ('Keras'),
    ('Scikit-learn'), ('Pandas'), ('NumPy'), ('Matplotlib'), ('Seaborn'),
    ('Data Analysis'), ('Data Visualization'), ('Natural Language Processing'),
    ('NLP'), ('Computer Vision'), ('OpenCV'),
    ('Git'), ('GitHub'), ('GitLab'), ('Bitbucket'), ('VS Code'), ('IntelliJ IDEA'),
    ('Eclipse'), ('Postman'), ('Insomnia'), ('Jira'), ('Trello'), ('Slack'),
    ('Figma'), ('Adobe XD'), ('Photoshop'),
    ('Jest'), ('Mocha'), ('Chai'), ('Selenium'), ('Cypress'), ('Pytest'),
    ('JUnit'), ('TestNG'), ('Unit Testing'), ('Integration Testing'), ('E2E Testing'),
    ('REST API'), ('GraphQL'), ('WebSocket'), ('gRPC'), ('Microservices'),
    ('OAuth'), ('JWT'), ('Blockchain'), ('Solidity'), ('Ethereum'), ('Web3'),
    ('API Development'), ('System Design'), ('Data Structures'), ('Algorithms'),
    ('OOP'), ('Functional Programming'), ('Agile'), ('Scrum'), ('Linux'),
    ('Ubuntu'), ('Windows'), ('macOS'), ('Nginx'), ('Apache'), ('RabbitMQ'),
    ('Kafka'), ('ElasticSearch'), ('Tableau'), ('Power BI');
