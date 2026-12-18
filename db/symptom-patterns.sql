BEGIN;
-- Preserve existing outcome invariants while admitting a same-day assessment.
DO $$
DECLARE item record;
BEGIN
  FOR item IN SELECT conname, pg_get_constraintdef(oid) AS definition
              FROM pg_constraint WHERE conrelid = 'assessments'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%within_24_48_hours%'
  LOOP
    EXECUTE format('ALTER TABLE assessments DROP CONSTRAINT %I', item.conname);
    EXECUTE format('ALTER TABLE assessments ADD CONSTRAINT %I %s',item.conname,
        replace(item.definition, '''within_24_48_hours''::text', '''within_24_48_hours''::text, ''same_day''::text'));
  END LOOP;
END $$;
INSERT INTO conditions(id,code_system,code,catalog_version,display_name,default_specialty_code,source_url,review_status) VALUES
('51adecce-46fe-517a-af0f-461c58a426ba','ICD-10','N30.0','patterns-1','Acute cystitis (lower urinary tract infection)','urology','https://www.nhs.uk/conditions/urinary-tract-infections-utis/','draft'),
('ba65c805-3f76-5a96-a59b-61fe8cf2e39b','ICD-10','N34.2','patterns-1','Urethritis','primary-care','https://www.nhs.uk/conditions/urethritis/','draft'),
('23c3389d-79c0-5532-98f7-d6763153323a','ICD-10','N20.0','patterns-1','Kidney stone','urology','https://www.nhs.uk/conditions/kidney-stones/','draft'),
('d398b106-5b2c-544c-9f49-f397a4cc2cbc','ICD-10','N41.0','patterns-1','Acute prostatitis','urology','https://www.nhs.uk/conditions/prostatitis/','draft'),
('b18ecfb6-1647-56a9-9426-7dd0e19d8b14','ICD-10','N10','patterns-1','Kidney infection','primary-care','https://www.nhs.uk/conditions/kidney-infection/','draft'),
('f2209b05-e011-50e9-9b47-e75d792e9cd8','ICD-10','N76.0','patterns-1','Vaginitis','obstetrics-gynaecology','https://www.nhs.uk/conditions/vaginitis/','draft'),
('a26c1381-3f1a-510e-a4d9-cc952a8c9bc8','ICD-10','K21.9','patterns-1','Acid reflux','gastroenterology','https://www.nhs.uk/conditions/heartburn-and-acid-reflux/','draft'),
('64fa8bb5-a107-5535-b0ef-5562e50611c8','ICD-10','K58.9','patterns-1','Irritable bowel syndrome','gastroenterology','https://www.nhs.uk/conditions/irritable-bowel-syndrome-ibs/','draft'),
('37635b09-10df-5295-8910-25632fbbaef3','ICD-10','K59.0','patterns-1','Constipation','primary-care','https://www.nhs.uk/conditions/constipation/','draft'),
('0c638ae1-0fc2-5619-a72a-e7080a9b687c','ICD-10','A09','patterns-1','Gastroenteritis','primary-care','https://www.nhs.uk/conditions/diarrhoea-and-vomiting/','draft'),
('7bb70ac4-631b-5082-826d-3dfe3b022663','ICD-10','K60.2','patterns-1','Anal fissure','general-surgery','https://www.nhs.uk/conditions/anal-fissure/','draft'),
('6d310619-21d7-5753-a58a-2050dacd1b69','ICD-10','K80.2','patterns-1','Gallstones','general-surgery','https://www.nhs.uk/conditions/gallstones/','draft'),
('90d18b0f-5cb3-5ddb-b33e-b8214c755e58','ICD-10','K90.0','patterns-1','Coeliac disease','gastroenterology','https://www.nhs.uk/conditions/coeliac-disease/','draft'),
('cd70d10c-15ec-5c4b-9d60-83387e542f83','ICD-10','J00','patterns-1','Common cold','primary-care','https://www.nhs.uk/conditions/common-cold/','draft'),
('5034c3ba-774d-55c0-b1a1-24efee784f11','ICD-10','J30.4','patterns-1','Allergic rhinitis','ent','https://www.nhs.uk/conditions/allergic-rhinitis/','draft'),
('977956f6-0bd7-5c28-b650-c6a415aa3275','ICD-10','J01.9','patterns-1','Sinusitis','ent','https://www.nhs.uk/conditions/sinusitis-sinus-infection/','draft'),
('4afe4daa-e7e1-5ed1-b340-9c6cd3002934','ICD-10','J45.9','patterns-1','Asthma','pulmonology','https://www.nhs.uk/conditions/asthma/','draft'),
('59b2b20f-e933-5476-ad83-9e0d5576a3a3','ICD-10','J18.9','patterns-1','Pneumonia','primary-care','https://www.nhs.uk/conditions/pneumonia/','draft'),
('97d4e404-2e09-5959-8734-c4601685995b','ICD-10','J20.9','patterns-1','Acute bronchitis','primary-care','https://www.nhs.uk/conditions/bronchitis/','draft'),
('274681d5-36cc-5252-9ce3-3e4fd0b8ba1e','ICD-10','J03.9','patterns-1','Tonsillitis','ent','https://www.nhs.uk/conditions/tonsillitis/','draft'),
('25c26949-82eb-5afe-86f4-4ba7a4588109','ICD-10','I48','patterns-1','Atrial fibrillation','cardiology','https://www.nhs.uk/conditions/atrial-fibrillation/','draft'),
('6022b0b4-34e9-5a09-a79a-a96f7eae6c67','ICD-10','I50.9','patterns-1','Heart failure','cardiology','https://www.nhs.uk/conditions/heart-failure/','draft'),
('dee2f371-3c33-541e-a4a0-7d3523a2c9c8','ICD-10','I95.1','patterns-1','Postural hypotension','primary-care','https://www.nhs.uk/conditions/low-blood-pressure-hypotension/','draft'),
('62eff562-20f3-52f6-95e3-c873c05224b2','ICD-10','L20.9','patterns-1','Atopic eczema','dermatology','https://www.nhs.uk/conditions/atopic-eczema/','draft'),
('d1b51b7f-93f1-504b-8f16-f64e080494c7','ICD-10','L23.9','patterns-1','Contact dermatitis','dermatology','https://www.nhs.uk/conditions/contact-dermatitis/','draft'),
('41bb9f97-3bce-50a8-89b5-aa65688450f0','ICD-10','L70.0','patterns-1','Acne','dermatology','https://www.nhs.uk/conditions/acne/','draft'),
('3ed6afa3-40e1-591f-b443-ac1620656de9','ICD-10','L40.9','patterns-1','Psoriasis','dermatology','https://www.nhs.uk/conditions/psoriasis/','draft'),
('26e28164-4b19-5630-b204-bdf570eb9dcc','ICD-10','B35.4','patterns-1','Ringworm','dermatology','https://www.nhs.uk/conditions/ringworm/','draft'),
('3d9ab3fd-f434-5b48-85e0-2b8c83528d55','ICD-10','B02.9','patterns-1','Shingles','dermatology','https://www.nhs.uk/conditions/shingles/','draft'),
('99da9d99-8c2a-5bef-9dcb-60942dd2ca4d','ICD-10','L50.9','patterns-1','Urticaria','dermatology','https://www.nhs.uk/conditions/hives/','draft'),
('a4583d9a-82e7-50ba-ac14-86bd8c7a8995','ICD-10','M17.9','patterns-1','Knee osteoarthritis','orthopaedics','https://www.nhs.uk/conditions/osteoarthritis/','draft'),
('e8f90fbf-886d-5c6f-8ce7-fde2206efea7','ICD-10','M06.9','patterns-1','Rheumatoid arthritis','rheumatology','https://www.nhs.uk/conditions/rheumatoid-arthritis/','draft'),
('efbc429e-a63c-50f9-a692-efee36cbefba','ICD-10','M10.9','patterns-1','Gout','rheumatology','https://www.nhs.uk/conditions/gout/','draft'),
('1f4f0506-a593-564a-89e4-11b4c6070fbc','ICD-10','M72.2','patterns-1','Plantar fasciitis','orthopaedics','https://www.nhs.uk/conditions/plantar-fasciitis/','draft'),
('e67daeda-4ac8-5590-ae3f-acae9c3233bc','ICD-10','M54.3','patterns-1','Sciatica','orthopaedics','https://www.nhs.uk/conditions/sciatica/','draft'),
('1e736280-4e66-583f-a0a1-2f4927a9e862','ICD-10','G56.0','patterns-1','Carpal tunnel syndrome','orthopaedics','https://www.nhs.uk/conditions/carpal-tunnel-syndrome/','draft'),
('a2c4a166-5f1d-5b55-ba1f-df8659b4978f','ICD-10','G43.9','patterns-1','Migraine','neurology','https://www.nhs.uk/conditions/migraine/','draft'),
('2521f6d0-c791-522b-8ff0-73a5a7b80541','ICD-10','G44.2','patterns-1','Tension headache','primary-care','https://www.nhs.uk/conditions/tension-headaches/','draft'),
('155183d2-8546-5d24-bd35-257879333808','ICD-10','H81.1','patterns-1','Positional vertigo','ent','https://www.nhs.uk/conditions/vertigo/','draft'),
('42fb63ad-76f2-5a5f-af45-5bdecc544277','ICD-10','G25.0','patterns-1','Essential tremor','neurology','https://www.nhs.uk/conditions/tremor-or-shaking-hands/','draft'),
('c645b071-47b8-5ce0-b105-2407bb3d933a','ICD-10','H60.9','patterns-1','Otitis externa','ent','https://www.nhs.uk/conditions/ear-infections/','draft'),
('8704fe88-d94c-585c-ae65-60ad16485f9f','ICD-10','H66.9','patterns-1','Middle ear infection','ent','https://www.nhs.uk/conditions/ear-infections/','draft'),
('c5e4c1ac-c1dd-53e6-a9e6-f420e59ae2f0','ICD-10','H61.2','patterns-1','Earwax blockage','ent','https://www.nhs.uk/conditions/earwax-build-up/','draft'),
('103fd898-8420-5f29-a738-dd26d38866d9','ICD-10','H10.9','patterns-1','Conjunctivitis','ophthalmology','https://www.nhs.uk/conditions/conjunctivitis/','draft'),
('caa50926-a031-5ebc-abc1-0ba38d7d8dd2','ICD-10','H04.1','patterns-1','Dry eye','ophthalmology','https://www.nhs.uk/conditions/dry-eyes/','draft'),
('87bfb54c-a0fe-5c1a-b9e6-c92308c3e21f','ICD-10','H00.0','patterns-1','Stye','ophthalmology','https://www.nhs.uk/conditions/stye/','draft'),
('0108e060-f4d1-5bb9-880b-39e22493c19e','ICD-10','H26.9','patterns-1','Cataract','ophthalmology','https://www.nhs.uk/conditions/cataracts/','draft'),
('bdda5b6d-fa4b-5729-8ee1-e1767c24fba6','ICD-10','N94.6','patterns-1','Painful periods','obstetrics-gynaecology','https://www.nhs.uk/conditions/period-pain/','draft'),
('9388c9cd-dcd2-5482-b19b-a4e3ba8e47ea','ICD-10','N80.9','patterns-1','Endometriosis','obstetrics-gynaecology','https://www.nhs.uk/conditions/endometriosis/','draft'),
('ade2ce54-3b45-5aa2-b12d-c34119ac7b5f','ICD-10','E28.2','patterns-1','Polycystic ovary syndrome','obstetrics-gynaecology','https://www.nhs.uk/conditions/polycystic-ovary-syndrome-pcos/','draft'),
('bbe9ec16-24b8-51f8-bb6e-45b12160d2e0','ICD-10','N95.1','patterns-1','Menopausal symptoms','obstetrics-gynaecology','https://www.nhs.uk/conditions/menopause/','draft'),
('da72a1df-ad7f-58b9-a828-e81db8611387','ICD-10','B08.4','patterns-1','Hand, foot and mouth disease','paediatrics','https://www.nhs.uk/conditions/hand-foot-mouth-disease/','draft'),
('a1e8a0cc-8333-5e74-8e1e-5e25eb38f92e','ICD-10','J05.0','patterns-1','Croup','paediatrics','https://www.nhs.uk/conditions/croup/','draft'),
('03e112e5-cd2c-51e7-969d-7d7d3f748e34','ICD-10','B01.9','patterns-1','Chickenpox','paediatrics','https://www.nhs.uk/conditions/chickenpox/','draft'),
('ac6cb9b1-b513-5f30-83f5-10da8b805cef','ICD-10','L22','patterns-1','Nappy rash','paediatrics','https://www.nhs.uk/baby/caring-for-a-newborn/nappy-rash/','draft'),
('62231c3b-d20f-5e24-ae08-52bfe7af12a9','ICD-10','E14.9','patterns-1','Diabetes mellitus (type requires testing)','endocrinology','https://www.nhs.uk/conditions/type-2-diabetes/','draft'),
('18131106-ee62-5315-8d81-5c27c1b16ac2','ICD-10','E03.9','patterns-1','Underactive thyroid','endocrinology','https://www.nhs.uk/conditions/underactive-thyroid-hypothyroidism/','draft'),
('f8972d5a-db9d-5e74-8082-7c91e2053e99','ICD-10','E05.9','patterns-1','Overactive thyroid','endocrinology','https://www.nhs.uk/conditions/overactive-thyroid-hyperthyroidism/','draft'),
('c62a107d-ec04-5d90-801d-23470822792b','ICD-10','D50.9','patterns-1','Iron deficiency anaemia','primary-care','https://www.nhs.uk/conditions/iron-deficiency-anaemia/','draft'),
('073ce4a4-eab6-5db2-a764-54a0337adfbe','ICD-10','F41.1','patterns-1','Generalised anxiety','psychiatry','https://www.nhs.uk/conditions/generalised-anxiety-disorder/','draft'),
('33a36809-4e83-5a55-aacb-da47174fdd1d','ICD-10','F32.9','patterns-1','Depressive episode','psychiatry','https://www.nhs.uk/mental-health/conditions/depression-in-adults/symptoms/','draft'),
('c73c3f4a-0951-5c2a-953d-dfec917fbad6','ICD-10','F51.0','patterns-1','Insomnia','primary-care','https://www.nhs.uk/conditions/insomnia/','draft'),
('51f48ff8-680d-5906-9f41-18eeb5d04e92','ICD-10','F42.9','patterns-1','Obsessive compulsive disorder','psychiatry','https://www.nhs.uk/conditions/obsessive-compulsive-disorder-ocd/','draft');
COMMIT;
