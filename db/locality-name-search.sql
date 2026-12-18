BEGIN;

CREATE INDEX directory_localities_name_without_spaces
    ON directory_localities (replace(lower(name), ' ', ''));

COMMIT;
