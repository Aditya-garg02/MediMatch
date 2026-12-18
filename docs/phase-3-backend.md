# MediMatch · FastAPI backend

## What runs

The API implements email OTP, rotating sessions, consent, emergency screening, private uploads, asynchronous extraction, observation review, assessment results, history, laboratory trends, directory search, feedback, deletion, and directory administration. The [OpenAPI contract](openapi.yaml) is served by the app at `/api/v1/openapi.json`, with Swagger UI at `/api/v1/docs`.

The default processing mode is for local portfolio testing with synthetic data. The default decision engine supports a small synthetic rule and abstains on unsupported cases. The backend also supports a versioned clinical rules file linked to approved condition records. Its rules use confirmed observations and explicitly entered symptom phrases, with authored reasoning, evidence strength, urgency and visit questions. Clinical review and the independent evaluation in Phase 6 are required before real-user decisions. The text emergency gate is an English prototype. A lab's reported abnormal flag is retained separately from the numeric and reference fields.

To exercise the suggestion flow with synthetic input, use **Try a mild symptom example** in the demo. It shows two possible causes for a fixed case, with reasoning and sources. The report example uses a file marked `Synthetic laboratory report` with a line such as `HbA1c 6.1 % 4.0 - 5.6 H`. Confirm the extracted observation before assessing. The original synthetic text `Synthetic demo: my sample report has elevated HbA1c.` also works. [NHS common cold](https://www.nhs.uk/conditions/common-cold/) · [NHS allergic rhinitis](https://www.nhs.uk/conditions/allergic-rhinitis/)

Emergency responses identify the warning signs that triggered the call action. They skip the condition suggestion flow. For supported terms in other descriptions, an insufficient result can include general educational reading about causes without estimating the person's cause or urgency. [India emergency response](https://www.mha.gov.in/emergency-response-support-system-erss) · [NHS chest pain](https://www.nhs.uk/symptoms/chest-pain/) · [NHS stroke symptoms](https://www.nhs.uk/conditions/stroke/symptoms/)

## Find specialist centers across India

The nearby mode continues to use a radius from 1 to 50 km. A separate nationwide mode works without a search center. From a non-emergency result, the frontend can pass its specialty code to the nationwide endpoint. Users can also search directly by care need.

```text
GET /api/v1/directory/care-needs?q=skin+doctor
GET /api/v1/directory/specialist-centers?need=urology
GET /api/v1/directory/specialist-centers?need=cancer-care
GET /api/v1/directory/specialist-centers?need=heart-surgery&listingType=hospital
GET /api/v1/directory/specialist-centers?specialtyCode=cardiothoracic-surgery
```

The nationwide catalog includes thirteen source-linked hospital campuses or departments with primary-source links and check dates. National Cancer Grid membership and published hospital department capabilities support inclusion. Results appear alphabetically within each listing type and include the underlying evidence. Independent clinical outcomes would be needed to rank providers by quality. Each registered specialty has its own search, and cancer care and heart surgery also have grouped searches. The generic specialty endpoint also returns matching published and verified doctor profiles when available. [National Cancer Grid](https://www.ncgindia.org/hospitals-and-institutions/members) · [AIIMS New Delhi](https://aiims.edu/index.php/en/departments-and-centers/specialty-centers?id=258) · [SCTIMST](https://new1.sctimst.ac.in/about-sctimst/departments-divisions/hospital-wing/cardiovascular-and-thoracic-surgery-department/)

A doctor enters the national results only with a matching specialty, a current reviewed registration, and a dated practice affiliation at a published facility. Publication requires a privileged reviewer with MFA. The starter catalog contains facilities. Phase 5 adds the nationwide OSM and locality snapshots and authorized clinician feeds. Where provider coverage is sparse, the API reports missing listings or unavailable sources explicitly. Google Places is optional live facility enrichment.

## Run locally

1. Prepare Python 3.12 or newer, a local PostgreSQL database with PostGIS, and a local SMTP inbox such as Mailpit on port 1025. Install Poppler and Tesseract for image or scanned PDF extraction. Optional voice input also needs FFprobe and the configured transcription provider.
2. Set the database URL and apply the SQL files in order to an empty developer database.

   ```powershell
   $env:MM_DATABASE_URL = 'postgresql://medimatch:REPLACE_ME@127.0.0.1:5432/medimatch'
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/phase-1-schema.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/phase-3-migration.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/phase-3-catalog.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/phase-5-migration.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/locality-name-search.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/demo-symptom-example.sql
   psql $env:MM_DATABASE_URL -v ON_ERROR_STOP=1 -f db/directory-specialties.sql
   ```

   The baseline and migration are one-time scripts. Extensions must already be available to the database.

3. Set the backend environment from the project root. Keep generated secrets outside version control.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
   $env:MM_SIGNING_KEY = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
   $env:MM_ENCRYPTION_KEY = .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   $env:MM_ORIGIN = 'http://localhost:8000'
   $env:PYTHONPATH = 'backend'
   .\.venv\Scripts\python.exe -m uvicorn medimatch.main:app --no-access-log
   ```

   Reuse the same database URL and keys in the worker process. Local file objects are encrypted under `.medimatch/`. Preserve the key when restarting a test environment that contains previously encrypted files.

4. In another terminal with the same settings, start the worker with `python -m medimatch.worker`. Open `http://localhost:8000/api/v1/docs` or query the public endpoints. Run private endpoint checks with a client that sends the exact configured `Origin`, accepts the session cookies, and copies the CSRF cookie into the `X-CSRF-Token` header. Keep the local environment loopback-only.

The optional provider settings are `MM_GOOGLE_PLACES_KEY`, and for external parsing or transcription, `MM_OPENAI_KEY` plus `MM_EXTRACTION_MODEL` or `MM_TRANSCRIPTION_MODEL`. External requests require explicit member consent. The OCR pipeline works locally without a model key. For a protected deployment use an isolated scanning/processing worker, a private S3-compatible bucket, an encrypted Postgres deployment with verified TLS, managed secrets, database least privilege and row isolation, and backup deletion procedures. The local bootstrap does not provision those controls or live vendor credentials.

## What could go wrong

- **A national listing lacks the procedure a user needs.** Show the specific evidence and its date. Keep specialty matching narrow, remove stale entries, and direct users to confirm the service and appointment availability with the provider.
- **A clinician registration or practice changes.** Review the source again and unpublish the profile when the remaining evidence is insufficient. Credential checks and practice dates gate the national results.
- **OCR misreads a decimal or encounters an unsupported layout.** Preserve page provenance, require review, and offer a safe insufficient-result state. Retry temporary worker failures and keep unreadable files quarantined.
- **A safety phrase is ambiguous or in an unsupported language.** Keep emergency access visible and evaluate ambiguity separately. Real-user rollout requires representative language coverage and clinical validation.
- **A credential, uploads worker, or provider is unavailable.** Return an actionable error, serve independent facility data where it exists, and preserve idempotent retries.

Phase 4 builds the user-facing screens, including the separate India-wide specialist discovery flow.
