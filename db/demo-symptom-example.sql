BEGIN;

INSERT INTO conditions (id, code_system, code, catalog_version, display_name, default_specialty_code, source_url, review_status)
VALUES
    ('dff114a1-6a21-4354-a9a4-8b947c0ac9aa', 'synthetic', 'common-cold', '1',
     'Common cold', 'primary-care', 'https://www.nhs.uk/conditions/common-cold/', 'draft'),
    ('afe2c173-588b-4459-8a93-0fe1d318bf3b', 'synthetic', 'allergic-rhinitis', '1',
     'Allergic rhinitis', 'primary-care', 'https://www.nhs.uk/conditions/allergic-rhinitis/', 'draft')
ON CONFLICT (id) DO NOTHING;

COMMIT;
