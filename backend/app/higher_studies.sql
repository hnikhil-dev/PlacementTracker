CREATE TABLE IF NOT EXISTS higher_studies_records (
    id CHAR(36) PRIMARY KEY,
    academic_year_id CHAR(36) NOT NULL,
    user_id CHAR(36) NOT NULL,
    institution VARCHAR(255) NOT NULL,
    course VARCHAR(255) NOT NULL,
    country VARCHAR(100) NOT NULL,
    admission_year SMALLINT UNSIGNED NOT NULL,
    status VARCHAR(20) NOT NULL,
    remarks TEXT,
    revision INT NOT NULL DEFAULT 1,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_higher_studies_year_student (academic_year_id, user_id),
    FOREIGN KEY (academic_year_id) REFERENCES academic_years(id),
    FOREIGN KEY (user_id) REFERENCES users(id),
    CHECK (status IN ('Applied', 'Admitted', 'Enrolled', 'Declined'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS higher_studies_proofs (
    record_id CHAR(36) PRIMARY KEY,
    file_name VARCHAR(200) NOT NULL,
    mime_type VARCHAR(32) NOT NULL,
    content MEDIUMBLOB NOT NULL,
    FOREIGN KEY (record_id) REFERENCES higher_studies_records(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
