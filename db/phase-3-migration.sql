BEGIN;

ALTER TABLE reports ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision > 0);
ALTER TABLE reports ADD COLUMN failure_code text;
ALTER TABLE reports ADD COLUMN safety_review_required boolean NOT NULL DEFAULT false;
ALTER TABLE reports ADD COLUMN synthetic_fixture boolean NOT NULL DEFAULT false;
ALTER TABLE reports ADD COLUMN save_to_history boolean NOT NULL DEFAULT false;
ALTER TABLE assessments ADD COLUMN save_to_history boolean NOT NULL DEFAULT false;
ALTER TABLE assessments ADD COLUMN public_result_ciphertext bytea;
ALTER TABLE doctors ADD COLUMN revision integer NOT NULL DEFAULT 1;
ALTER TABLE sessions ADD COLUMN family_id uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE sessions ADD COLUMN verified_login_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE sessions ADD COLUMN mfa_until timestamptz;
ALTER TABLE doctor_credentials ADD COLUMN reviewed_by uuid REFERENCES users ON DELETE SET NULL;
ALTER TABLE jobs ADD COLUMN lease_token uuid;

CREATE TABLE request_limits (
    bucket text NOT NULL,
    window_start timestamptz NOT NULL,
    count integer NOT NULL DEFAULT 1,
    PRIMARY KEY (bucket, window_start)
);

CREATE TABLE idempotency_records (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    operation text NOT NULL,
    request_key text NOT NULL,
    request_digest bytea NOT NULL,
    resource_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (user_id, operation, request_key)
);

CREATE TABLE directory_localities (
    code text PRIMARY KEY,
    name text NOT NULL,
    district text,
    state text NOT NULL,
    pin_code text,
    location geography(Point, 4326) NOT NULL
);
CREATE INDEX directory_localities_pin ON directory_localities (pin_code);

CREATE TABLE admin_totp (
    user_id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    secret_ciphertext bytea NOT NULL,
    last_counter bigint NOT NULL DEFAULT -1
);

CREATE INDEX jobs_purge_pending ON jobs (run_after) WHERE completed_at IS NULL AND kind = 'purge_object';
COMMIT;
