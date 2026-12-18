BEGIN;

CREATE INDEX directory_localities_gn_location ON directory_localities USING gist (location) WHERE code LIKE 'gn:%';

COMMIT;
