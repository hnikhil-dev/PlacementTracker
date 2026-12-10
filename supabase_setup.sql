-- Placement Tracker - Unified Enterprise Supabase Bootstrap & Migration SQL
-- Covers: Academic Years, Branches, Student Academic Records, Exam Section,
-- Placement Policies, Companies & Comms, Drives, Applications (+ 2-offer trigger),
-- Student Resumes, Assessment Rubrics & Records, Training, Industrial Visits,
-- Quiz Sessions, Audit Logs, Master Skills, and RLS policies.
-- Safe to re-run (idempotent).

BEGIN;

-- 0) Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============================================================================
-- 1) USERS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash TEXT,
    password TEXT,
    role VARCHAR(50) NOT NULL DEFAULT 'student',
    resume_link TEXT,
    skills TEXT[] NOT NULL DEFAULT '{}',
    verified_skills TEXT[] NOT NULL DEFAULT '{}',
    batch_year INTEGER DEFAULT 0,
    department VARCHAR(120),
    cgpa NUMERIC(4,2),
    college_verified BOOLEAN NOT NULL DEFAULT FALSE,
    reset_token TEXT,
    reset_token_expiry TIMESTAMPTZ,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    token_version INTEGER NOT NULL DEFAULT 1,
    must_change_password BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.users ALTER COLUMN role SET DEFAULT 'student';
ALTER TABLE public.users ALTER COLUMN college_verified SET DEFAULT FALSE;
ALTER TABLE public.users ALTER COLUMN created_at SET DEFAULT NOW();
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE public.users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;

DO $$
BEGIN
    UPDATE public.users
    SET role = lower(trim(role))
    WHERE role IS NOT NULL AND role <> lower(trim(role));

    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'users_role_check'
          AND conrelid = 'public.users'::regclass
    ) THEN
        ALTER TABLE public.users DROP CONSTRAINT users_role_check;
    END IF;
    ALTER TABLE public.users
        ADD CONSTRAINT users_role_check CHECK (role IN ('student', 'admin', 'exam_section'));
END $$;

CREATE INDEX IF NOT EXISTS idx_users_email ON public.users (email);
CREATE INDEX IF NOT EXISTS idx_users_role ON public.users (role);
CREATE INDEX IF NOT EXISTS idx_users_college_verified ON public.users (college_verified);

-- ============================================================================
-- 2) ACADEMIC YEARS & BRANCHES
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.academic_years (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    label VARCHAR(30) NOT NULL UNIQUE,
    start_date DATE,
    end_date DATE,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_academic_years_single_active
    ON public.academic_years (is_active) WHERE is_active = TRUE;

CREATE TABLE IF NOT EXISTS public.branches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(20) NOT NULL UNIQUE,
    name VARCHAR(120) NOT NULL UNIQUE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 3) STUDENT ACADEMIC RECORDS (1 row per student per academic_year_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.student_academic_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    branch_id UUID REFERENCES public.branches (id),
    study_year INTEGER NOT NULL CHECK (study_year IN (1, 2, 3, 4)),
    is_dse BOOLEAN NOT NULL DEFAULT FALSE,
    batch_year INTEGER,
    roll_number VARCHAR(50),
    tenth_pct NUMERIC(5,2),
    twelfth_pct NUMERIC(5,2),
    diploma_pct NUMERIC(5,2),
    aggregate_pct NUMERIC(5,2),
    cgpa NUMERIC(4,2),
    active_atkt_count INTEGER,
    verification_status VARCHAR(20) NOT NULL DEFAULT 'Pending'
        CHECK (verification_status IN ('Pending', 'Verified', 'Rejected')),
    marks_locked BOOLEAN NOT NULL DEFAULT FALSE,
    exam_remark TEXT,
    verified_by UUID REFERENCES public.users (id),
    verified_at TIMESTAMPTZ,
    career_preference VARCHAR(30) DEFAULT 'Placement'
        CHECK (career_preference IN ('Placement', 'Higher Studies', 'Startup', 'Already Employed')),
    is_already_employed BOOLEAN NOT NULL DEFAULT FALSE,
    consent_signed BOOLEAN NOT NULL DEFAULT FALSE,
    consent_signed_at TIMESTAMPTZ,
    english_gradation VARCHAR(20)
        CHECK (english_gradation IN ('Excellent', 'Good', 'Average', 'Poor')),
    expected_companies TEXT[] NOT NULL DEFAULT '{}',
    expected_locations TEXT[] NOT NULL DEFAULT '{}',
    expected_package_lpa NUMERIC(8,2),
    is_graduated BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, academic_year_id)
);

-- Drop redundant branch_name if it existed from an earlier draft (Loophole 3.3)
ALTER TABLE public.student_academic_records DROP COLUMN IF EXISTS branch_name;
ALTER TABLE public.student_academic_records ADD COLUMN IF NOT EXISTS roll_number VARCHAR(50);
ALTER TABLE public.student_academic_records ADD COLUMN IF NOT EXISTS is_graduated BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.student_academic_records ALTER COLUMN active_atkt_count DROP DEFAULT;
ALTER TABLE public.student_academic_records ALTER COLUMN active_atkt_count DROP NOT NULL;

CREATE INDEX IF NOT EXISTS idx_sar_year_branch_study_verif
    ON public.student_academic_records (academic_year_id, branch_id, study_year, verification_status);
CREATE INDEX IF NOT EXISTS idx_sar_year_atkt_agg
    ON public.student_academic_records (academic_year_id, active_atkt_count, aggregate_pct);

-- ============================================================================
-- 4) PLACEMENT POLICIES (1 row per academic_year_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.placement_policies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL UNIQUE REFERENCES public.academic_years (id) ON DELETE CASCADE,
    min_aggregate_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    max_active_atkt INTEGER NOT NULL DEFAULT 0,
    max_offers_per_student INTEGER NOT NULL DEFAULT 2,
    allow_higher_studies BOOLEAN NOT NULL DEFAULT FALSE,
    allow_startup BOOLEAN NOT NULL DEFAULT FALSE,
    require_mock_interview_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_mock_interview_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    require_language_test_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_language_test_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    require_aptitude_pass BOOLEAN NOT NULL DEFAULT TRUE,
    min_aptitude_avg_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    waive_unscheduled_training_gate BOOLEAN NOT NULL DEFAULT TRUE,
    aptitude_frequency VARCHAR(30) NOT NULL DEFAULT 'Bi-weekly'
        CHECK (aptitude_frequency IN ('Weekly', 'Bi-weekly', 'Monthly', 'Custom')),
    ranking_weights JSONB NOT NULL DEFAULT '{"cgpa": 10, "verified_skills": 8, "mock_interview": 0.4, "language_test": 0.2, "aptitude_avg": 0.4, "offers": 25, "shortlisted": 10, "applications": 2, "college_verified": 5}'::jsonb
);

ALTER TABLE public.placement_policies
    ADD COLUMN IF NOT EXISTS waive_unscheduled_training_gate BOOLEAN NOT NULL DEFAULT TRUE;

-- ============================================================================
-- 5) MASTER SKILLS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.skills (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_skills_name ON public.skills (name);

-- ============================================================================
-- 6) COMPANIES & COMPANY COMMUNICATIONS (Global Directory + Year-Scoped Comms)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.companies (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL UNIQUE,
    industry VARCHAR(120),
    website TEXT,
    location VARCHAR(255),
    hr_name VARCHAR(150),
    hr_email VARCHAR(255),
    hr_phone VARCHAR(50),
    relationship_status VARCHAR(40) NOT NULL DEFAULT 'Active'
        CHECK (relationship_status IN ('Prospect', 'Outreach', 'Active', 'MoU Signed', 'On Hold')),
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 7) INTERNSHIPS / DRIVES TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.internships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_name VARCHAR(255) NOT NULL,
    role_title VARCHAR(255) NOT NULL,
    description TEXT,
    stipend VARCHAR(120),
    duration VARCHAR(120),
    mode VARCHAR(60),
    type VARCHAR(60) NOT NULL DEFAULT 'Internship',
    location VARCHAR(255),
    required_skills TEXT[] NOT NULL DEFAULT '{}',
    deadline DATE,
    posted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    academic_year_id UUID REFERENCES public.academic_years (id),
    company_id UUID REFERENCES public.companies (id) ON DELETE SET NULL,
    min_tenth_pct NUMERIC(5,2),
    min_twelfth_or_diploma_pct NUMERIC(5,2),
    min_aggregate_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    max_active_atkt INTEGER NOT NULL DEFAULT 0,
    allowed_branches TEXT[] NOT NULL DEFAULT '{}',
    allowed_study_years INTEGER[] NOT NULL DEFAULT '{}',
    allow_dse BOOLEAN NOT NULL DEFAULT TRUE,
    allowed_batch_years INTEGER[] NOT NULL DEFAULT '{}',
    allow_higher_studies_override BOOLEAN,
    allow_startup_override BOOLEAN,
    package_lpa NUMERIC(8,2),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

ALTER TABLE public.internships ALTER COLUMN type SET DEFAULT 'Internship';
ALTER TABLE public.internships ALTER COLUMN posted_at SET DEFAULT NOW();
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS academic_year_id UUID REFERENCES public.academic_years (id);
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS company_id UUID REFERENCES public.companies (id) ON DELETE SET NULL;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS min_tenth_pct NUMERIC(5,2);
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS min_twelfth_or_diploma_pct NUMERIC(5,2);
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS min_aggregate_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS max_active_atkt INTEGER NOT NULL DEFAULT 0;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allowed_branches TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allowed_study_years INTEGER[] NOT NULL DEFAULT '{}';
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allow_dse BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allowed_batch_years INTEGER[] NOT NULL DEFAULT '{}';
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allow_higher_studies_override BOOLEAN;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS allow_startup_override BOOLEAN;
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS package_lpa NUMERIC(8,2);
ALTER TABLE public.internships ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

CREATE INDEX IF NOT EXISTS idx_internships_posted_at ON public.internships (posted_at DESC);
CREATE INDEX IF NOT EXISTS idx_internships_deadline ON public.internships (deadline);
CREATE INDEX IF NOT EXISTS idx_internships_year ON public.internships (academic_year_id);
CREATE INDEX IF NOT EXISTS idx_internships_required_skills_gin ON public.internships USING GIN (required_skills);

CREATE TABLE IF NOT EXISTS public.company_communications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id UUID NOT NULL REFERENCES public.companies (id) ON DELETE CASCADE,
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    internship_id UUID REFERENCES public.internships (id) ON DELETE SET NULL,
    contacted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    channel VARCHAR(30) NOT NULL
        CHECK (channel IN ('Email', 'Phone Call', 'Meeting', 'Campus Visit', 'MoU / Document')),
    contact_person VARCHAR(150),
    subject VARCHAR(255) NOT NULL,
    summary TEXT NOT NULL,
    outcome VARCHAR(120),
    next_followup_date DATE,
    attachment_url TEXT,
    logged_by UUID REFERENCES public.users (id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_company_comms_company_year
    ON public.company_communications (company_id, academic_year_id, contacted_at DESC);

-- ============================================================================
-- 8) APPLICATIONS TABLE + 2-OFFER TRIGGER (Loophole 1.1, 2.9, 3.4)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    internship_id UUID NOT NULL REFERENCES public.internships (id) ON DELETE CASCADE,
    status VARCHAR(30) NOT NULL DEFAULT 'Applied',
    ai_reason TEXT,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_admin_override BOOLEAN NOT NULL DEFAULT FALSE,
    override_reason TEXT,
    applied_by_admin_id UUID REFERENCES public.users (id),
    resume_snapshot JSONB,
    UNIQUE (user_id, internship_id)
);

ALTER TABLE public.applications ALTER COLUMN status SET DEFAULT 'Applied';
ALTER TABLE public.applications ALTER COLUMN applied_at SET DEFAULT NOW();
ALTER TABLE public.applications ADD COLUMN IF NOT EXISTS is_admin_override BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.applications ADD COLUMN IF NOT EXISTS override_reason TEXT;
ALTER TABLE public.applications ADD COLUMN IF NOT EXISTS applied_by_admin_id UUID REFERENCES public.users (id);
ALTER TABLE public.applications ADD COLUMN IF NOT EXISTS resume_snapshot JSONB;

DO $$
BEGIN
    UPDATE public.applications SET status = 'Applied' WHERE lower(trim(status)) IN ('applied', 'pending') AND status <> 'Applied';
    UPDATE public.applications SET status = 'Shortlisted' WHERE lower(trim(status)) = 'shortlisted' AND status <> 'Shortlisted';
    UPDATE public.applications SET status = 'Offered' WHERE lower(trim(status)) IN ('offered', 'accepted') AND status <> 'Offered';
    UPDATE public.applications SET status = 'Rejected' WHERE lower(trim(status)) = 'rejected' AND status <> 'Rejected';

    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'applications_status_check'
          AND conrelid = 'public.applications'::regclass
    ) THEN
        ALTER TABLE public.applications DROP CONSTRAINT applications_status_check;
    END IF;
    ALTER TABLE public.applications
        ADD CONSTRAINT applications_status_check
        CHECK (status IN ('Applied', 'Shortlisted', 'Offered', 'Rejected', 'Offer Declined / Revoked'));
END $$;

CREATE INDEX IF NOT EXISTS idx_applications_user_id ON public.applications (user_id);
CREATE INDEX IF NOT EXISTS idx_applications_internship_id ON public.applications (internship_id);
CREATE INDEX IF NOT EXISTS idx_applications_status ON public.applications (status);
CREATE INDEX IF NOT EXISTS idx_applications_applied_at ON public.applications (applied_at DESC);

CREATE OR REPLACE FUNCTION public.enforce_max_offers_per_year()
RETURNS TRIGGER AS $$
DECLARE
    v_year_id UUID;
    v_max_offers INTEGER;
    v_current_offers INTEGER;
BEGIN
    IF NEW.status <> 'Offered' THEN
        RETURN NEW;
    END IF;

    SELECT academic_year_id INTO v_year_id
    FROM public.internships
    WHERE id = NEW.internship_id;

    IF v_year_id IS NULL THEN
        SELECT COUNT(*) INTO v_current_offers
        FROM public.applications
        WHERE user_id = NEW.user_id
          AND status = 'Offered'
          AND id <> NEW.id;
        v_max_offers := 2;
    ELSE
        SELECT COALESCE(pp.max_offers_per_student, 2) INTO v_max_offers
        FROM public.placement_policies pp
        WHERE pp.academic_year_id = v_year_id;

        IF v_max_offers IS NULL THEN
            v_max_offers := 2;
        END IF;

        SELECT COUNT(*) INTO v_current_offers
        FROM public.applications a
        JOIN public.internships i ON i.id = a.internship_id
        WHERE a.user_id = NEW.user_id
          AND i.academic_year_id = v_year_id
          AND a.status = 'Offered'
          AND a.id <> NEW.id;
    END IF;

    IF v_current_offers >= v_max_offers THEN
        RAISE EXCEPTION 'Student has already reached the maximum limit of % offer(s) for this academic year.', v_max_offers;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_enforce_max_offers_per_year ON public.applications;
CREATE TRIGGER trg_enforce_max_offers_per_year
    BEFORE INSERT OR UPDATE OF status ON public.applications
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_max_offers_per_year();

-- ============================================================================
-- 9) QUIZ ATTEMPTS & SERVER-SIDE QUIZ SESSIONS
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.quiz_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    skill_name VARCHAR(120) NOT NULL,
    score INTEGER NOT NULL,
    passed BOOLEAN NOT NULL DEFAULT FALSE,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_id ON public.quiz_attempts (user_id);
CREATE INDEX IF NOT EXISTS idx_quiz_attempts_created_at ON public.quiz_attempts (attempted_at DESC);

CREATE TABLE IF NOT EXISTS public.quiz_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    skill_name VARCHAR(120) NOT NULL,
    questions JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    submitted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_quiz_sessions_user ON public.quiz_sessions (user_id, created_at DESC);

-- ============================================================================
-- 10) STUDENT RESUMES (In-Portal Resume Builder)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.student_resumes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL UNIQUE REFERENCES public.users (id) ON DELETE CASCADE,
    headline VARCHAR(180),
    career_objective TEXT,
    phone VARCHAR(30),
    linkedin_url TEXT,
    github_url TEXT,
    portfolio_url TEXT,
    projects JSONB NOT NULL DEFAULT '[]'::jsonb,
    experience JSONB NOT NULL DEFAULT '[]'::jsonb,
    certifications JSONB NOT NULL DEFAULT '[]'::jsonb,
    achievements JSONB NOT NULL DEFAULT '[]'::jsonb,
    selected_template VARCHAR(40) NOT NULL DEFAULT 'ats-classic',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 11) ASSESSMENT RUBRICS & RECORDS (Loopholes 2.5 & 4.2)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.assessment_rubrics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    assessment_type VARCHAR(40) NOT NULL
        CHECK (assessment_type IN ('Mock Interview', 'Post-Training Interview Test')),
    parameters JSONB NOT NULL DEFAULT '[{"key":"technical","label":"Technical Knowledge","max_marks":25},{"key":"communication","label":"Communication","max_marks":25},{"key":"grooming","label":"Grooming & Presentation","max_marks":25},{"key":"confidence","label":"Confidence & Attitude","max_marks":25}]'::jsonb,
    qualifying_pct NUMERIC(5,2) NOT NULL DEFAULT 60.00,
    UNIQUE (academic_year_id, assessment_type)
);

CREATE TABLE IF NOT EXISTS public.assessment_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    assessment_type VARCHAR(40) NOT NULL
        CHECK (assessment_type IN ('Mock Interview', 'Language & Soft-Skills', 'Post-Training Interview Test', 'Aptitude Mock Test')),
    round_label VARCHAR(80),
    parameter_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
    rubric_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
    score_obtained NUMERIC(6,2) NOT NULL,
    max_score NUMERIC(6,2) NOT NULL DEFAULT 100.00,
    percentage NUMERIC(5,2) GENERATED ALWAYS AS (
        CASE WHEN max_score > 0 THEN ROUND((score_obtained / max_score) * 100, 2) ELSE 0 END
    ) STORED,
    passed BOOLEAN NOT NULL,
    remarks TEXT,
    conducted_on DATE NOT NULL DEFAULT CURRENT_DATE,
    recorded_by UUID REFERENCES public.users (id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.assessment_records ADD COLUMN IF NOT EXISTS rubric_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE INDEX IF NOT EXISTS idx_assessment_records_lookup
    ON public.assessment_records (academic_year_id, user_id, assessment_type, conducted_on DESC);

-- ============================================================================
-- 12) TRAINING SESSIONS & ENROLLMENTS
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.training_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(40) NOT NULL
        CHECK (category IN ('Interview & Grooming', 'English & Soft-Skills', 'Aptitude', 'Technical')),
    trainer_name VARCHAR(150),
    schedule_datetime TIMESTAMPTZ,
    venue VARCHAR(200),
    description TEXT,
    target_branches TEXT[] NOT NULL DEFAULT '{}',
    status VARCHAR(20) NOT NULL DEFAULT 'Scheduled'
        CHECK (status IN ('Scheduled', 'In Progress', 'Completed', 'Cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.training_enrollments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES public.training_sessions (id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    assignment_source VARCHAR(20) NOT NULL DEFAULT 'Auto'
        CHECK (assignment_source IN ('Auto', 'Admin')),
    trigger_reason TEXT,
    attendance_status VARCHAR(20) NOT NULL DEFAULT 'Enrolled'
        CHECK (attendance_status IN ('Enrolled', 'Attended', 'Absent', 'Completed')),
    completion_remarks TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (session_id, user_id)
);

-- ============================================================================
-- 13) INDUSTRIAL VISITS & REGISTRATIONS + COMPANY NAME SYNC TRIGGER
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.industrial_visits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID NOT NULL REFERENCES public.academic_years (id) ON DELETE CASCADE,
    company_name VARCHAR(200) NOT NULL,
    company_id UUID REFERENCES public.companies (id) ON DELETE SET NULL,
    industry_domain VARCHAR(120),
    visit_date TIMESTAMPTZ NOT NULL,
    rsvp_deadline TIMESTAMPTZ,
    venue VARCHAR(255) NOT NULL,
    coordinator_name VARCHAR(150),
    target_branches TEXT[] NOT NULL DEFAULT '{}',
    target_study_years INTEGER[] NOT NULL DEFAULT '{}',
    max_capacity INTEGER,
    itinerary TEXT,
    post_visit_report TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'Scheduled'
        CHECK (status IN ('Scheduled', 'Completed', 'Cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.industrial_visits ADD COLUMN IF NOT EXISTS rsvp_deadline TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS public.visit_registrations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    visit_id UUID NOT NULL REFERENCES public.industrial_visits (id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    rsvp_status VARCHAR(20) NOT NULL DEFAULT 'Registered'
        CHECK (rsvp_status IN ('Registered', 'Cancelled')),
    attendance_status VARCHAR(20) NOT NULL DEFAULT 'Pending'
        CHECK (attendance_status IN ('Pending', 'Present', 'Absent')),
    feedback TEXT,
    registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (visit_id, user_id)
);

CREATE OR REPLACE FUNCTION public.sync_company_name_references()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.name IS DISTINCT FROM OLD.name THEN
        UPDATE public.industrial_visits
        SET company_name = NEW.name
        WHERE company_id = NEW.id;

        UPDATE public.internships
        SET company_name = NEW.name
        WHERE company_id = NEW.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_sync_company_name ON public.companies;
CREATE TRIGGER trg_sync_company_name
    AFTER UPDATE OF name ON public.companies
    FOR EACH ROW
    EXECUTE FUNCTION public.sync_company_name_references();

-- ============================================================================
-- 14) AUDIT LOGS (Loophole 3.2)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year_id UUID REFERENCES public.academic_years (id) ON DELETE SET NULL,
    entity_type VARCHAR(60) NOT NULL,
    entity_id UUID,
    action VARCHAR(60) NOT NULL,
    old_values JSONB,
    new_values JSONB,
    actor_id UUID REFERENCES public.users (id) ON DELETE SET NULL,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON public.audit_logs (entity_type, entity_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_year ON public.audit_logs (academic_year_id, created_at DESC);

-- ============================================================================
-- 14B) IN-APP NOTIFICATIONS (Exam, Shortlist/Offer, Training Alerts)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    title VARCHAR(180) NOT NULL,
    message TEXT NOT NULL,
    category VARCHAR(40) NOT NULL DEFAULT 'General',
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_unread
    ON public.notifications (user_id, is_read, created_at DESC);

-- ============================================================================
-- 15) SUPABASE STORAGE BUCKET FOR LEGACY RESUMES (Optional)
-- ============================================================================
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema = 'storage' AND table_name = 'buckets') THEN
        INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
        VALUES ('resumes', 'resumes', TRUE, 5242880, ARRAY['application/pdf'])
        ON CONFLICT (id) DO UPDATE
        SET public = EXCLUDED.public,
            file_size_limit = EXCLUDED.file_size_limit,
            allowed_mime_types = EXCLUDED.allowed_mime_types;
    END IF;
END $$;

-- ============================================================================
-- 16) SEED DATA: MASTER SKILLS & DEFAULT BRANCHES
-- ============================================================================
INSERT INTO public.branches (code, name) VALUES
    ('COMP', 'Computer Engineering'),
    ('IT', 'Information Technology'),
    ('ENTC', 'Electronics & Telecommunication'),
    ('MECH', 'Mechanical Engineering'),
    ('CIVIL', 'Civil Engineering'),
    ('AIDS', 'Artificial Intelligence & Data Science')
ON CONFLICT (code) DO NOTHING;

INSERT INTO public.skills (name) VALUES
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
    ('Supabase'), ('Firestore'), ('CouchDB'),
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
    ('Kafka'), ('ElasticSearch'), ('Tableau'), ('Power BI')
ON CONFLICT (name) DO NOTHING;

-- ============================================================================
-- 17) ROW LEVEL SECURITY (RLS) CONFIGURATION
-- ============================================================================
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'users', 'skills', 'internships', 'applications', 'quiz_attempts',
        'quiz_sessions', 'academic_years', 'branches', 'student_academic_records',
        'placement_policies', 'student_resumes', 'assessment_rubrics',
        'assessment_records', 'training_sessions', 'training_enrollments',
        'industrial_visits', 'visit_registrations', 'companies',
        'company_communications', 'audit_logs', 'notifications'
    ] LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', tbl);
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = tbl
              AND policyname = format('Allow service_role full access on %s', tbl)
        ) THEN
            EXECUTE format(
                'CREATE POLICY %I ON public.%I FOR ALL TO service_role USING (true) WITH CHECK (true);',
                format('Allow service_role full access on %s', tbl),
                tbl
            );
        END IF;
    END LOOP;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'skills' AND policyname = 'Allow public read on skills'
    ) THEN
        CREATE POLICY "Allow public read on skills" ON public.skills FOR SELECT TO public USING (true);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'branches' AND policyname = 'Allow public read on branches'
    ) THEN
        CREATE POLICY "Allow public read on branches" ON public.branches FOR SELECT TO public USING (true);
    END IF;
END $$;

COMMIT;
