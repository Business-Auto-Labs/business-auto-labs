-- Synthetic Phase 1 schema fixture. All names, URLs, and contact values are test-only placeholders.
PRAGMA foreign_keys = ON;
CREATE TABLE niches (
    id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, slug VARCHAR(120) NOT NULL UNIQUE,
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
INSERT INTO niches VALUES (1, 'Fixture Cafe Niche', 'cafes', '2026-01-01 00:00:00', '2026-01-01 00:00:00');

CREATE TABLE countries (
    id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, code VARCHAR(8) NOT NULL UNIQUE,
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
INSERT INTO countries VALUES (1, 'Fixture India', 'IN', '2026-01-01 00:00:00', '2026-01-01 00:00:00');

CREATE TABLE regions (
    id INTEGER PRIMARY KEY, country_id INTEGER NOT NULL, name VARCHAR(120) NOT NULL,
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
INSERT INTO regions VALUES (1, 1, 'Fixture Maharashtra', '2026-01-01 00:00:00', '2026-01-01 00:00:00');

CREATE TABLE cities (
    id INTEGER PRIMARY KEY, region_id INTEGER NOT NULL, name VARCHAR(120) NOT NULL,
    created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL
);
INSERT INTO cities VALUES (1, 1, 'Fixture Mumbai', '2026-01-01 00:00:00', '2026-01-01 00:00:00');

CREATE TABLE data_sources (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, base_url VARCHAR(512));
INSERT INTO data_sources VALUES (1, 'Sanitized Phase 1 fixture source', 'https://source.example.test/');

CREATE TABLE leads (
    id INTEGER PRIMARY KEY, business_name VARCHAR(255) NOT NULL, niche_id INTEGER NOT NULL,
    country_id INTEGER NOT NULL, region_id INTEGER, city_id INTEGER,
    address TEXT, website VARCHAR(512), public_phone VARCHAR(80), public_email VARCHAR(320),
    original_source VARCHAR(120), original_source_url TEXT, data_source_id INTEGER,
    created_at DATETIME NOT NULL, qualification_score FLOAT NOT NULL, crm_status VARCHAR(50) NOT NULL
);
INSERT INTO leads VALUES (
    41, 'Sanitized Fixture Cafe', 1, 1, 1, 1, '1 Test Lane', NULL, NULL, NULL,
    'Sanitized fixture', 'https://source.example.test/place/41', 1,
    '2026-01-02 03:04:05', 0.75, 'contacted'
);

CREATE TABLE lead_contacts (
    id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL, contact_type VARCHAR(30) NOT NULL,
    value VARCHAR(512) NOT NULL, is_primary BOOLEAN NOT NULL DEFAULT 0
);
INSERT INTO lead_contacts VALUES (91, 41, 'email', 'hello@fixture.example.test', 1);
INSERT INTO lead_contacts VALUES (92, 41, 'phone', '+91-000-000-0000', 0);

CREATE TABLE email_verifications (
    id INTEGER PRIMARY KEY, lead_contact_id INTEGER NOT NULL, status VARCHAR(30) NOT NULL,
    verified_at DATETIME NOT NULL
);
INSERT INTO email_verifications VALUES (73, 91, 'valid', '2026-01-03 04:05:06');

CREATE TABLE lead_assignments (
    id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL, user_id INTEGER,
    assigned_at DATETIME NOT NULL
);
INSERT INTO lead_assignments VALUES (55, 41, NULL, '2026-01-04 05:06:07');

CREATE TABLE suppression_records (
    id INTEGER PRIMARY KEY, value VARCHAR(320) NOT NULL, reason TEXT,
    created_at DATETIME NOT NULL
);
INSERT INTO suppression_records VALUES (62, 'stop@fixture.example.test', 'Synthetic test only', '2026-01-05 06:07:08');
