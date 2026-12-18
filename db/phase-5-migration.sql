BEGIN;

CREATE TABLE directory_import_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL CHECK (source IN ('osm', 'geonames_localities', 'geonames_pins', 'authorized_clinic', 'icd11')),
    dataset_key text NOT NULL,
    source_url text NOT NULL,
    license_name text NOT NULL,
    source_as_of timestamptz,
    checksum_sha256 text NOT NULL CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
    accepted_count integer NOT NULL CHECK (accepted_count >= 0),
    stats jsonb NOT NULL DEFAULT '{}',
    published_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, dataset_key, checksum_sha256)
);
CREATE INDEX directory_import_latest ON directory_import_runs (source, dataset_key, published_at DESC);
CREATE INDEX facility_sources_freshness ON facility_sources (source, last_seen_at DESC);

CREATE TABLE facility_specialties (
    hospital_id uuid NOT NULL REFERENCES hospitals ON DELETE CASCADE,
    specialty_code text NOT NULL REFERENCES specialties,
    source text NOT NULL CHECK (source IN ('osm', 'clinic_partner')),
    PRIMARY KEY (hospital_id, specialty_code, source)
);

CREATE INDEX directory_localities_lower_name ON directory_localities (lower(name) text_pattern_ops);
CREATE TABLE clinic_feed_doctors (
    feed_id text NOT NULL,
    external_id text NOT NULL,
    doctor_id uuid NOT NULL REFERENCES doctors ON DELETE CASCADE,
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (feed_id, external_id),
    UNIQUE (doctor_id)
);

COMMIT;
