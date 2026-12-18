BEGIN;

INSERT INTO specialties (code,name) VALUES
 ('physiotherapy','Physiotherapy'),('diabetology','Diabetology')
ON CONFLICT (code) DO NOTHING;

ALTER TABLE facility_specialties ADD COLUMN confidence numeric(3,2);
ALTER TABLE facility_specialties ADD COLUMN evidence jsonb;
ALTER TABLE facility_specialties ADD COLUMN inferred boolean NOT NULL DEFAULT false;
ALTER TABLE facility_specialties ADD COLUMN checked_at timestamptz;
ALTER TABLE facility_specialties ADD CONSTRAINT specialty_confidence_range
 CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1);
ALTER TABLE hospitals ADD COLUMN directory_state text;
ALTER TABLE hospitals ADD COLUMN directory_district text;

COMMIT;
