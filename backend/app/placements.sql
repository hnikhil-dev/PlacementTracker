-- Additive upgrade for both fresh and existing installations.
CREATE TABLE IF NOT EXISTS placement_records (
    id CHAR(36) PRIMARY KEY,
    academic_year_id CHAR(36) NOT NULL,
    user_id CHAR(36) NOT NULL,
    application_id CHAR(36) UNIQUE,
    company_name VARCHAR(255) NOT NULL,
    role_title VARCHAR(255) NOT NULL,
    package_lpa DECIMAL(8,2),
    location VARCHAR(255),
    source VARCHAR(15) NOT NULL,
    status VARCHAR(24) NOT NULL,
    selection_date DATE,
    expected_joining DATE,
    joined_on DATE,
    confirmation VARCHAR(32),
    remarks TEXT,
    closure_reason TEXT,
    revision INT NOT NULL DEFAULT 1,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    FOREIGN KEY (academic_year_id) REFERENCES academic_years(id),
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (application_id) REFERENCES applications(id),
    CHECK (package_lpa IS NULL OR package_lpa > 0),
    CHECK (source IN ('On campus', 'Off campus')),
    CHECK (status IN ('Offered','Accepted','Joined','Declined','Revoked','Declined / revoked')),
    INDEX idx_placement_year_student (academic_year_id, user_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS placement_proofs (
    id CHAR(36) PRIMARY KEY,
    placement_id CHAR(36) NOT NULL,
    file_name VARCHAR(200) NOT NULL,
    mime_type VARCHAR(32) NOT NULL,
    content MEDIUMBLOB NOT NULL,
    FOREIGN KEY (placement_id) REFERENCES placement_records(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Preserve the original combined outcome when the older record does not say which.
INSERT INTO placement_records
    (id, academic_year_id, user_id, application_id, company_name, role_title,
     package_lpa, location, source, status, closure_reason)
SELECT a.id, i.academic_year_id, a.user_id, a.id, i.company_name, i.role_title,
       IF(i.package_lpa > 0, i.package_lpa, NULL), i.location, 'On campus',
       IF(a.status='Offered', 'Offered', 'Declined / revoked'),
       IF(a.status='Offered', NULL, a.ai_reason)
FROM applications a JOIN internships i ON i.id=a.internship_id
LEFT JOIN placement_records p ON p.application_id=a.id
WHERE i.academic_year_id IS NOT NULL AND p.id IS NULL
  AND a.status IN ('Offered','Offer Declined / Revoked')
ON DUPLICATE KEY UPDATE revision=placement_records.revision;
