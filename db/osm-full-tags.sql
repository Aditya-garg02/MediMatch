BEGIN;

ALTER TABLE hospitals ADD COLUMN public_website text;
ALTER TABLE hospitals ADD COLUMN osm_field_sources jsonb NOT NULL DEFAULT '{}';

CREATE TABLE osm_health_facilities (
    external_id text PRIMARY KEY CHECK (external_id ~ '^(node|way|relation)/[1-9][0-9]*$'),
    kind text NOT NULL CHECK (kind IN ('hospital','clinic','doctors','dentist','pharmacy','laboratory','blood_donation')),
    name text,
    city text,
    address text,
    phone text,
    website text,
    opening_hours text,
    raw_tags jsonb NOT NULL CHECK (jsonb_typeof(raw_tags) = 'object'),
    geometry geometry(Geometry,4326) NOT NULL,
    location geography(Point,4326) NOT NULL,
    observed_at timestamptz NOT NULL
);
CREATE INDEX osm_health_facilities_location ON osm_health_facilities USING gist (location);

COMMIT;
