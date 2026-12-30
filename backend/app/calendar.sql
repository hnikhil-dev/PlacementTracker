CREATE TABLE IF NOT EXISTS calendar_events (
    id CHAR(36) PRIMARY KEY,
    academic_year_id CHAR(36) NOT NULL,
    title VARCHAR(200) NOT NULL,
    category VARCHAR(40) NOT NULL,
    starts_at DATETIME NOT NULL,
    all_day BOOLEAN NOT NULL,
    venue VARCHAR(200) NOT NULL DEFAULT '',
    description VARCHAR(1500) NOT NULL DEFAULT '',
    staff_id CHAR(36),
    audience VARCHAR(12) NOT NULL,
    branch_ids JSON NOT NULL,
    study_years JSON NOT NULL,
    cancelled BOOLEAN NOT NULL DEFAULT FALSE,
    revision INT UNSIGNED NOT NULL DEFAULT 1,
    FOREIGN KEY (academic_year_id) REFERENCES academic_years(id),
    FOREIGN KEY (staff_id) REFERENCES users(id) ON DELETE SET NULL,
    CHECK (audience IN ('Staff', 'Students')),
    INDEX idx_calendar_year_date (academic_year_id, starts_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS activity_tasks (
    id CHAR(36) PRIMARY KEY,
    academic_year_id CHAR(36) NOT NULL,
    title VARCHAR(200) NOT NULL,
    description VARCHAR(1500) NOT NULL DEFAULT '',
    due_on DATE,
    staff_id CHAR(36),
    completed BOOLEAN NOT NULL DEFAULT FALSE,
    revision INT UNSIGNED NOT NULL DEFAULT 1,
    FOREIGN KEY (academic_year_id) REFERENCES academic_years(id),
    FOREIGN KEY (staff_id) REFERENCES users(id) ON DELETE SET NULL,
    INDEX idx_tasks_year_status (academic_year_id, completed, due_on)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
