BEGIN;
INSERT INTO specialties (code, name) VALUES
    ('urology', 'Urology'),
    ('dermatology', 'Dermatology'),
    ('nephrology', 'Nephrology'),
    ('ent', 'Ear, nose and throat (ENT)'),
    ('orthopaedics', 'Orthopaedics'),
    ('paediatrics', 'Paediatrics'),
    ('obstetrics-gynaecology', 'Obstetrics and gynaecology'),
    ('psychiatry', 'Psychiatry'),
    ('neurology', 'Neurology'),
    ('ophthalmology', 'Ophthalmology'),
    ('gastroenterology', 'Gastroenterology'),
    ('pulmonology', 'Pulmonology'),
    ('general-surgery', 'General surgery'),
    ('rheumatology', 'Rheumatology'),
    ('dentistry', 'Dentistry'),
    ('haematology', 'Haematology'),
    ('neurosurgery', 'Neurosurgery'),
    ('geriatrics', 'Geriatrics'),
    ('infectious-diseases', 'Infectious diseases'),
    ('rehabilitation', 'Physical medicine and rehabilitation')
ON CONFLICT (code) DO NOTHING;
COMMIT;
