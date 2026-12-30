CREATE TABLE IF NOT EXISTS alumni_activity (
    user_id CHAR(36) NOT NULL,
    revision INT UNSIGNED NOT NULL,
    activity VARCHAR(30) NOT NULL,
    organization VARCHAR(255) NOT NULL DEFAULT '',
    role_or_course VARCHAR(255) NOT NULL DEFAULT '',
    location VARCHAR(255) NOT NULL DEFAULT '',
    started_on DATE,
    details VARCHAR(1000) NOT NULL DEFAULT '',
    recorded_by VARCHAR(10) NOT NULL,
    actor_id CHAR(36),
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (user_id, revision),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE SET NULL,
    CHECK (activity IN ('Employed', 'Higher studies', 'Self-employed', 'Preparing for exams', 'Seeking employment', 'Other')),
    CHECK (recorded_by IN ('Alumnus', 'Staff'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS alumni_follow_ups (
    user_id CHAR(36) NOT NULL,
    revision INT UNSIGNED NOT NULL,
    outcome VARCHAR(35) NOT NULL,
    next_on DATE NOT NULL,
    notes VARCHAR(1000) NOT NULL DEFAULT '',
    actor_id CHAR(36),
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (user_id, revision),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE SET NULL,
    CHECK (outcome IN ('Reached', 'No response', 'Contact details outdated'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
