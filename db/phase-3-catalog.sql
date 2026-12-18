BEGIN;
INSERT INTO specialties (code,name) VALUES
    ('primary-care','Primary care'), ('endocrinology','Endocrinology'),
    ('cardiology','Cardiology'), ('cardiothoracic-surgery','Cardiothoracic surgery'),
    ('oncology','Oncology'), ('medical-oncology','Medical oncology'),
    ('surgical-oncology','Surgical oncology'), ('radiation-oncology','Radiation oncology')
ON CONFLICT (code) DO NOTHING;

INSERT INTO conditions (id,code_system,code,catalog_version,display_name,default_specialty_code,source_url,review_status)
VALUES ('c0a252d1-1165-41f7-b1a7-ccecafa0753f','synthetic','glucose-regulation','1',
    'Possible abnormal glucose regulation','endocrinology','urn:medimatch:synthetic-fixture','draft')
ON CONFLICT (id) DO NOTHING;
COMMIT;
