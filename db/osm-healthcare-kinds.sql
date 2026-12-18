BEGIN;

ALTER TABLE osm_health_facilities DROP CONSTRAINT osm_health_facilities_kind_check;
ALTER TABLE osm_health_facilities ADD CONSTRAINT osm_health_facilities_kind_check CHECK (
    kind IN ('hospital','clinic','doctors','dentist','pharmacy','laboratory','blood_donation','other_healthcare')
);

COMMIT;
