-- MediMatch Phase 1 baseline. Apply to an empty PostgreSQL database with PostGIS.
-- Later migrations will provision runtime roles and row-level security.
BEGIN;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL CHECK (email <> '' AND email = lower(btrim(email))),
    role text NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'directory_admin')),
    locale text NOT NULL DEFAULT 'en-IN',
    created_at timestamptz NOT NULL DEFAULT now(),
    deletion_requested_at timestamptz
);
CREATE UNIQUE INDEX users_email_unique ON users (email);

CREATE TABLE auth_challenges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL,
    code_digest bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts_remaining smallint NOT NULL CHECK (attempts_remaining >= 0),
    consumed_at timestamptz
);
CREATE INDEX auth_challenges_expiry ON auth_challenges (expires_at);

CREATE TABLE sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    refresh_token_digest bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX sessions_user ON sessions (user_id);

CREATE TABLE consent_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('intake_processing', 'history', 'external_processing')),
    notice_version text NOT NULL,
    granted boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX consent_events_user_purpose ON consent_events (user_id, purpose, created_at DESC);

CREATE TABLE reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('lab_report', 'prescription', 'discharge_summary', 'other')),
    object_key text NOT NULL UNIQUE,
    media_type text NOT NULL CHECK (media_type IN ('application/pdf', 'image/jpeg', 'image/png')),
    status text NOT NULL CHECK (status IN ('quarantined', 'processing', 'needs_review', 'ready', 'failed')),
    collected_on date,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    UNIQUE (user_id, id)
);
CREATE INDEX reports_user_created ON reports (user_id, created_at DESC);
CREATE INDEX reports_expiry ON reports (expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE extracted_values (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    report_id uuid NOT NULL REFERENCES reports ON DELETE CASCADE,
    test_name text NOT NULL,
    test_code text,
    specimen_code text,
    raw_value text NOT NULL,
    numeric_value numeric,
    value_relation text CHECK (value_relation IN ('=', '<', '<=', '>', '>=')),
    raw_unit text,
    canonical_value numeric,
    canonical_unit text,
    reference_text text,
    reference_low numeric,
    reference_high numeric,
    raw_abnormal_flag text,
    abnormal_flag text NOT NULL DEFAULT 'unknown'
        CHECK (abnormal_flag IN ('low', 'normal', 'high', 'critical', 'abnormal', 'unknown')),
    source_page integer NOT NULL CHECK (source_page >= 1),
    source_bbox jsonb,
    observed_on date,
    parser_version text NOT NULL,
    confirmation text NOT NULL DEFAULT 'unreviewed'
        CHECK (confirmation IN ('unreviewed', 'confirmed', 'corrected', 'rejected')),
    CHECK (reference_low IS NULL OR reference_high IS NULL OR reference_low <= reference_high),
    CHECK ((canonical_value IS NULL) = (canonical_unit IS NULL))
);
CREATE INDEX extracted_values_report ON extracted_values (report_id);
CREATE INDEX extracted_values_trend ON extracted_values (report_id, test_code, observed_on)
    WHERE confirmation IN ('confirmed', 'corrected') AND canonical_value IS NOT NULL;

CREATE TABLE specialties (
    code text PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE conditions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code_system text NOT NULL,
    code text NOT NULL,
    catalog_version text NOT NULL,
    display_name text NOT NULL,
    default_specialty_code text REFERENCES specialties,
    source_url text NOT NULL,
    review_status text NOT NULL CHECK (review_status IN ('draft', 'approved', 'retired')),
    reviewed_at timestamptz,
    CHECK (review_status <> 'approved' OR reviewed_at IS NOT NULL),
    UNIQUE (code_system, code, catalog_version)
);

CREATE TABLE assessments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    report_id uuid,
    input_kind text NOT NULL CHECK (input_kind IN ('symptoms', 'report', 'combined')),
    symptom_ciphertext bytea,
    outcome text NOT NULL CHECK (outcome IN ('pending', 'emergency', 'suggestions', 'insufficient', 'unavailable')),
    urgency text CHECK (urgency IN ('emergency', 'within_24_48_hours', 'routine')),
    specialty_code text REFERENCES specialties,
    questions_ciphertext bytea,
    ruleset_version text NOT NULL,
    model_version text,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    UNIQUE (user_id, id),
    UNIQUE (id, outcome),
    FOREIGN KEY (user_id, report_id) REFERENCES reports (user_id, id) ON DELETE CASCADE,
    CHECK ((input_kind IN ('report', 'combined')) = (report_id IS NOT NULL)),
    CHECK (
        (outcome = 'emergency' AND urgency IS NOT DISTINCT FROM 'emergency'
            AND specialty_code IS NULL AND questions_ciphertext IS NULL)
        OR (outcome = 'suggestions' AND urgency IS NOT NULL
            AND urgency IN ('within_24_48_hours', 'routine') AND specialty_code IS NOT NULL)
        OR (outcome IN ('pending', 'insufficient', 'unavailable') AND urgency IS NULL
            AND specialty_code IS NULL AND questions_ciphertext IS NULL)
    )
);
CREATE INDEX assessments_user_created ON assessments (user_id, created_at DESC);
CREATE INDEX assessments_report ON assessments (user_id, report_id);
CREATE INDEX assessments_expiry ON assessments (expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE assessment_suggestions (
    assessment_id uuid NOT NULL,
    assessment_outcome text GENERATED ALWAYS AS ('suggestions'::text) STORED,
    condition_id uuid NOT NULL REFERENCES conditions,
    rank smallint NOT NULL CHECK (rank BETWEEN 1 AND 5),
    evidence_strength text NOT NULL CHECK (evidence_strength IN ('limited', 'moderate', 'strong')),
    specialty_code text NOT NULL REFERENCES specialties,
    rationale_ciphertext bytea NOT NULL,
    PRIMARY KEY (assessment_id, condition_id),
    UNIQUE (assessment_id, rank),
    FOREIGN KEY (assessment_id, assessment_outcome)
        REFERENCES assessments (id, outcome) ON DELETE CASCADE
);

CREATE TABLE doctors (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    display_name text NOT NULL,
    years_experience smallint CHECK (years_experience >= 0),
    experience_as_of date,
    gender text,
    languages text[] NOT NULL DEFAULT '{}',
    profile_source_url text,
    profile_checked_at timestamptz,
    is_published boolean NOT NULL DEFAULT false
);

CREATE TABLE doctor_specialties (
    doctor_id uuid NOT NULL REFERENCES doctors ON DELETE CASCADE,
    specialty_code text NOT NULL REFERENCES specialties,
    PRIMARY KEY (doctor_id, specialty_code)
);

CREATE TABLE doctor_credentials (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    doctor_id uuid NOT NULL REFERENCES doctors ON DELETE CASCADE,
    council text NOT NULL,
    registration_number text NOT NULL,
    qualifications text[] NOT NULL DEFAULT '{}',
    verification_status text NOT NULL
        CHECK (verification_status IN ('pending', 'verified', 'inconclusive', 'rejected')),
    verified_at timestamptz,
    source_url text,
    CHECK (verification_status <> 'verified' OR (verified_at IS NOT NULL AND source_url IS NOT NULL)),
    UNIQUE (council, registration_number)
);
CREATE INDEX doctor_credentials_doctor ON doctor_credentials (doctor_id);

-- Facilities include clinics. Store each physical doctor's practice location here.
CREATE TABLE hospitals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('hospital', 'clinic')),
    display_name text NOT NULL,
    address text,
    location geography(Point, 4326) NOT NULL,
    timezone text NOT NULL,
    public_phone text,
    opening_hours jsonb,
    source_url text,
    checked_at timestamptz,
    is_published boolean NOT NULL DEFAULT false
);
CREATE INDEX hospitals_location ON hospitals USING gist (location) WHERE is_published;

CREATE TABLE doctor_practices (
    doctor_id uuid NOT NULL REFERENCES doctors ON DELETE CASCADE,
    hospital_id uuid NOT NULL REFERENCES hospitals ON DELETE CASCADE,
    fee_minor_units integer CHECK (fee_minor_units >= 0),
    currency char(3),
    public_phone text,
    opening_hours jsonb,
    source_url text,
    checked_at timestamptz,
    CHECK ((fee_minor_units IS NULL) = (currency IS NULL)),
    PRIMARY KEY (doctor_id, hospital_id)
);
CREATE INDEX doctor_practices_hospital ON doctor_practices (hospital_id);

-- Persist only identifiers or metadata a source permits. Google listing details are live.
CREATE TABLE facility_sources (
    hospital_id uuid NOT NULL REFERENCES hospitals ON DELETE CASCADE,
    source text NOT NULL CHECK (source IN ('osm', 'google_places', 'clinic_partner')),
    external_id text NOT NULL,
    source_url text,
    last_seen_at timestamptz NOT NULL,
    PRIMARY KEY (source, external_id)
);
CREATE INDEX facility_sources_hospital ON facility_sources (hospital_id);

CREATE TABLE searches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    area_code text,
    radius_km smallint NOT NULL CHECK (radius_km BETWEEN 1 AND 50),
    result_count integer CHECK (result_count >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX searches_user ON searches (user_id, created_at DESC);
CREATE INDEX searches_expiry ON searches (expires_at);

CREATE TABLE feedback (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    assessment_id uuid,
    category text NOT NULL CHECK (category IN ('helpful', 'incorrect_extraction', 'safety', 'directory', 'other')),
    comment_ciphertext bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id, assessment_id) REFERENCES assessments (user_id, id) ON DELETE CASCADE
);
CREATE INDEX feedback_user_assessment ON feedback (user_id, assessment_id);

CREATE TABLE audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id uuid REFERENCES users ON DELETE SET NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid,
    decision text NOT NULL CHECK (decision IN ('allow', 'deny', 'error')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX audit_events_expiry ON audit_events (expires_at);

-- A leased queue lets a worker retry OCR and object deletion across restarts.
CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('extract_report', 'purge_object')),
    dedupe_key text NOT NULL UNIQUE,
    report_id uuid REFERENCES reports ON DELETE CASCADE,
    object_key text,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    run_after timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    completed_at timestamptz,
    CHECK (
        (kind = 'extract_report' AND report_id IS NOT NULL AND object_key IS NULL)
        OR (kind = 'purge_object' AND report_id IS NULL AND object_key IS NOT NULL)
    )
);
CREATE INDEX jobs_pending ON jobs (run_after) WHERE completed_at IS NULL;

COMMIT;
