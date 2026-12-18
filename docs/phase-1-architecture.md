# MediMatch · Phase 1 architecture

## Product boundary

Geographic scope: India-wide search across all states and union territories. Other planning assumptions are an adults-only, mobile-responsive web app, English for intake and interface copy, a four-week portfolio demo, and free tiers where feasible. Provider languages are filterable independently of the interface language. The public portfolio demo uses synthetic reports and symptom vignettes. Enabling real submissions or public-facing clinical suggestions requires clinical review, safety evaluation, privacy review, and operational readiness.

MediMatch helps people organize health information, prepare for a visit, and find relevant care. Result screens, including emergency and unavailable states, carry the disclaimer “MediMatch provides decision support and cannot diagnose you.” The emergency call action appears above it. The system excludes prescription generation, dosage guidance, and treatment instructions. Uploaded prescriptions and discharge summaries are input documents. Parsing extracts only relevant observations and lab values, with their evidence and provenance.

## System architecture

```mermaid
flowchart LR
    Browser["Next.js + Tailwind<br/>Patient and directory admin"]
    API["FastAPI<br/>OTP, access control, intake, search"]
    Safety["Versioned triage and<br/>result validation"]
    Worker["Python worker<br/>Scan, OCR, parse, purge"]
    DB[("PostgreSQL + PostGIS<br/>Private records, directory, job queue")]
    Objects[("Private object storage<br/>Quarantine and report files")]
    Model["LLM adapter<br/>Redacted text and schema"]
    Email["Transactional email<br/>OTP only"]
    Google["Google Places (New)<br/>Live facility lookup"]
    ETL["Scheduled ETL<br/>OSM + permissioned feeds"]
    Registry["NMC / state council<br/>Credential review"]

    Browser -->|HTTPS, same origin| API
    API --> Safety
    API --> DB
    API --> Objects
    API --> Email
    API -->|Location and directory terms only| Google
    Worker --> DB
    Worker --> Objects
    Worker -->|Minimum necessary approved text| Model
    Safety -->|Bounded evidence and candidate IDs| Model
    ETL -->|Validated, licensed records| DB
    Registry -->|Manual or authorized verification| API
```

- **Web.** Next.js with TypeScript and Tailwind supports a mobile-friendly upload, review, history, results and admin interface. Use Google Maps when displaying Places content on a map, with the required attribution. Use Leaflet with a policy-compliant tile source for the OSM fallback. Offer a usable list in both modes. [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies) · [OSM tile policy](https://operations.osmfoundation.org/policies/tiles/)
- **API and worker.** FastAPI with Pydantic, SQLAlchemy and Alembic keeps the OpenAPI contract and validation close to the Python implementation. Use a separate worker with bounded jobs and Postgres leases. Start with the embedded PDF text layer and use local Tesseract for scanned pages. Use an optional speech-to-text adapter with explicit processing consent, a reviewable transcript and no retained audio. Typing remains available.
- **Storage and deployment.** PostGIS supports indexed distance queries, PostgreSQL stores normalized data and job state, and a private S3-compatible bucket holds originals. Use Docker Compose locally, GitHub Actions for checks and image builds, and budget for managed storage and a durable worker if the hosted service processes real data. Use one public origin for browser traffic.
- **Auth.** Email OTP performs sign-up and sign-in. Require expiry, single use, rate limits, capped guesses, a keyed OTP digest, and generic responses that prevent account enumeration. Use a short-lived JWT and rotate a revocable refresh token stored as a digest. Set secure, HTTP-only cookies and validate origin or CSRF tokens for state-changing requests. Gate production admin access with a separately provisioned role and MFA.

## User flow

```mermaid
flowchart TD
    Entry["Landing page<br/>Emergency action always visible"] --> Auth["Email OTP and intake privacy notice"]
    Auth --> Intake["Current-symptom safety questions"]
    Intake --> Gate{"Emergency signal?"}
    Gate -->|Yes| Emergency["Emergency banner first<br/>India 112 • End assessment"]
    Gate -->|No| Choose{"Choose input"}
    Choose --> Text["Type symptoms or confirm voice transcript"]
    Choose --> Upload["Upload PDF, JPG or PNG"]
    Text --> Check{"Emergency / unclear / eligible"}
    Upload --> Extract["Quarantine, scan, OCR and validate"]
    Extract --> Review["Review observations and correct errors"]
    Review --> Check
    Check -->|Emergency| Emergency
    Check -->|Unclear| Unclear["Clarify or show an insufficient / unavailable state"]
    Check -->|Eligible| Results["Ranked suggestions, evidence strength,<br/>urgency, specialist, visit questions"]
    Results --> Directory["Allow location or select city / area<br/>Choose a radius from 1 to 50 km"]
    Entry -->|Browse without assessment| Directory
    Directory --> Listings["Map and filterable list<br/>Show missing and stale fields clearly"]
    Review -->|History opt-in| History["History, comparable trends and deletion"]
    Results -->|History opt-in| History
```

### Safety and output contract

1. Run server-side emergency screening on current symptom answers and reconfirm after transcript edits or report review. Use versioned, clinician-reviewed rules and a deterministic, localized emergency response. Include chest pain, stroke signs, severe bleeding, and suicidal thoughts in the review and test corpus. Emergency signals suppress suggestions and the ordinary directory call to action for that assessment. In India the emergency action calls **112**. [Ministry of Home Affairs ERSS](https://www.mha.gov.in/emergency-response-support-system-erss)
2. A document can mention symptoms that were historical, denied, or experienced by someone else. Ask about current status when time or subject is unclear. Missing information, unsupported language, unavailable safety rules, and ambiguous escalation produce an insufficient or unavailable state without routine reassurance.
3. Treat files, extracted text, and model responses as untrusted. Validate MIME and file signatures, restrict size/pages/pixels, scan and render in an isolated worker, and fail closed on bad inputs. Schema-check extracted values and verify each finding against the page evidence, decimal and unit syntax, and plausible field structure. Present uncertain fields for user correction. Preserve the report’s printed reference range and flag separately from any normalized calculation. Omit disputed fields from suggestions and trend charts.
4. Use a versioned, clinician-reviewed mapping from validated evidence to a bounded candidate catalog and specialist taxonomy. Rank eligible candidates by fit. Display “limited,” “moderate,” or “strong” evidence alongside a short explanation tied to confirmed findings. These are evidence grades. Disease probabilities would require representative calibration and independent validation. The model can draft structured wording from allowlisted candidates and evidence IDs. The server validates every reference and blocks unsupported claims, medication advice and model-generated providers. Urgency and emergency logic are server-controlled. Supported urgency levels are Emergency, See a doctor within 24–48 hours, and Routine.
5. Keep the 30-case minimum in Phase 6 for regression coverage. A real-user rollout needs independent clinician-labeled vignettes, separate evaluation data, emergency false-negative and over-triage reporting, extraction accuracy by field, abstention coverage, specialist agreement, and review of language and population coverage. Block release pending clinician sign-off on thresholds and critical cases.

### Directory and data collection

- Accept searches across all Indian states and union territories. Resolve city, town, village, area, or PIN code to a labeled center using an India-scoped geocoder or a licensed locality index. Disambiguate repeated names by district and state or union territory. Offer browser location with permission or a manual map pin, including when text lookup fails. Compute straight-line distance with PostGIS `ST_DWithin` and `ST_Distance` for records stored locally. Keep exact patient coordinates in memory for the request and leave guest searches out of user-linked history. Search the chosen 1–50 km radius, show the center and distance meaning, and label coverage and source availability. Distinguish zero listings within the radius, zero matches after filters, and temporarily unavailable data. Offer a wider radius, fewer filters, or nearby facilities when no verified specialist is listed.
- Start with live Places Nearby Search and on-demand Place Details for facilities. Use response field masks, result limits, request timeouts and quota controls. Display Google attribution and facility ratings/reviews at the facility level. Store permitted place IDs only and keep live details out of persistent indices, logs and analytics. Google Maps URLs can also be built from independently sourced directory information without an API key. [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies) · [Maps URLs](https://developers.google.com/maps/documentation/urls/get-started)
- Build the nationwide facility fallback from the Geofabrik India OpenStreetMap extract. The Phase 5 import job downloads the source and stream-filters hospital and clinic features before importing them into PostGIS. Browser users receive search results through the API. Compare the extract footprint against supported search areas and use permitted regional extracts or a licensed feed for any gaps. Use bounded Overpass requests for spot checks. Preserve OSM IDs and attribution, track dataset licensing and ODbL obligations, and retain the last successful snapshot if a refresh fails. Never send patient searches to shared Overpass instances. [Geofabrik India extract](https://download.geofabrik.de/asia/india/index.html) · [Overpass operator guidance](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) · [OSM license](https://www.openstreetmap.org/copyright)
- Source doctor identities, practice locations, hours, fees, experience, languages and gender from permissioned feeds or reviewed clinic submissions. Verify registration by matching council and registration number through NMC or the relevant state council. Verify qualifications and practice affiliation against separate evidence when necessary. Use a provenance label and verification date, retain inconclusive cases for review, and prevent fuzzy matches from granting verified status. Facility reviews and ratings belong to the facility. An individual doctor rating can appear only when its source explicitly rates that person and permits display. [NMC Indian Medical Register](https://nmc.org.in/information-desk/indian-medical-register)
- Verify nationwide behavior using a search fixture for each state and union territory, plus checks for metropolitan areas, smaller cities, rural localities, islands, ambiguous place names, sparse coverage and provider outages. Report freshness and observed facility and verified-doctor counts by region where available. Verified doctor coverage grows through authorized feeds and reviews. Search availability and listing completeness are measured independently.
- Filter by distance, rating, experience, consultation fee, open now, gender and language where supported. Use location-specific hours and timezone, and treat unavailable fields as unknown. Use stable sort keys with unknowns last and expose active filters. Capture provider contact and hours separately from facility contact and hours.
- Proposed schedule: weekly OSM and authorized partner-feed refresh, monthly credential freshness review plus manual correction, and live Google lookups on demand. Stage records, validate licenses and fields, upsert by source ID, flag ambiguous cross-source duplicates for review, and publish a successful batch atomically. WHO ICD-11 is a terminology source. Use licensed public datasets only after reviewing access and redistribution terms. Use synthetic clinician-reviewed vignettes for triage evaluation and PhysioNet’s MIMIC-IV demo for suitable pipeline fixtures, subject to its terms and setting limitations. [WHO ICD API](https://icd.who.int/icdapi/) · [PhysioNet MIMIC-IV demo](https://physionet.org/content/mimic-iv-demo/2.2/)

### Privacy and administration

Use India's Digital Personal Data Protection Act framework as the design baseline and confirm the applicable commencement dates, laws and vendor contracts before processing real data. Show versioned, purpose-specific notices; keep saved history and optional external processing separately controllable. Provide access, corrections, consent withdrawal, report/account deletion, and a grievance contact. Use only synthetic demo data by default. [DPDP Rules 2025, official Gazette](https://egazette.gov.in/WriteReadData/2025/267650.pdf?v=20260903012435)

Encrypt data in transit and at rest, including backups. Use managed keys and envelope encryption for free text, keep the bucket private with short-lived owner-authorized access, and audit access, exports, admin actions and deletions without logging medical content or precise location. A separately privileged admin can review directory changes and see aggregate metrics. Patient data requires explicit owner authorization at the API and row-level isolation in production. Directory admins receive no access to patient reports or symptom records.

Proposed retention defaults for review: process-only reports and assessments expire within 24 hours, opt-in history remains until withdrawal or deletion, search logs expire after 30 days, and security audit events and rolling backups expire after 90 days and 30 days, respectively, subject to applicable obligations. Immediately revoke access on deletion. Remove report rows and enqueue object deletion transactionally, retry object purge idempotently, and design restores to replay deletions before enabling access. Limit analytics to operational aggregates such as OCR failure and provider match rates without health inputs.

### Accounts and cost assumptions

- **Local development.** PostgreSQL/PostGIS, an S3-compatible local store, local Tesseract, test email via Mailpit, synthetic fixtures, and Leaflet can run without external accounts or API keys. A live map needs a permitted tiles source.
- **Google Cloud.** Create a project with billing, enable Places API (New) and Maps JavaScript API, and create a backend Places key and a referrer/API-restricted browser key. Enable Geocoding only if using it for area lookup. For eligible India billing, the listed free monthly caps include 35,000 Nearby Search Pro calls, 7,000 for each listed Enterprise or Enterprise + Atmosphere Nearby Search or Place Details SKU, and 70,000 Dynamic Maps loads. Field masks determine which SKU is billed. Use quotas and billing alerts. [India pricing](https://developers.google.com/maps/billing-and-pricing/pricing-india) · [India eligibility](https://developers.google.com/maps/billing-and-pricing/india)
- **Transactional email.** For hosted OTP, create a Resend account and sending API key and verify a sending domain for public recipients. Its free transactional tier lists 3,000 emails per month and 100 per day. [Resend pricing](https://resend.com/pricing)
- **LLM and speech-to-text.** For external model use, create a project with the chosen provider and a server-only key. Plan for metered usage. Use the local test adapter for keyless synthetic demos. Real health inputs require approved agreements, retention and transfer settings, and data minimization before enabling any external processor.
- **Imports and hosting.** Public Overpass and manual registry lookup do not require an app API key. WHO ICD API requires registration and client credentials if used programmatically. Create a GitHub account for CI and a hosting account for the selected platform. Final hosted free-tier fit, storage credentials and environment variables belong to Phase 7 after deployment choices are confirmed. [WHO ICD API](https://icd.who.int/icdapi/)

## Data model

```mermaid
erDiagram
    USERS ||--o{ REPORTS : owns
    USERS ||--o{ ASSESSMENTS : owns
    USERS ||--o{ SEARCHES : runs
    USERS ||--o{ FEEDBACK : submits
    USERS ||--o{ CONSENT_EVENTS : records
    USERS ||--o{ SESSIONS : opens
    REPORTS ||--o{ EXTRACTED_VALUES : contains
    REPORTS o|--o{ ASSESSMENTS : informs
    ASSESSMENTS o|--o{ FEEDBACK : receives
    ASSESSMENTS ||--o{ ASSESSMENT_SUGGESTIONS : yields
    CONDITIONS ||--o{ ASSESSMENT_SUGGESTIONS : appears_in
    SPECIALTIES o|--o{ CONDITIONS : routes
    SPECIALTIES ||--o{ DOCTOR_SPECIALTIES : categorizes
    DOCTORS ||--o{ DOCTOR_SPECIALTIES : lists
    DOCTORS ||--o{ DOCTOR_CREDENTIALS : holds
    DOCTORS ||--o{ DOCTOR_PRACTICES : works_at
    HOSPITALS ||--o{ DOCTOR_PRACTICES : hosts
    HOSPITALS ||--o{ FACILITY_SOURCES : references
```

The [reference SQL](../db/phase-1-schema.sql) defines the keys, checks, lifecycle fields and spatial index. Reports and assessments use composite ownership keys to prevent cross-account links. Trends use confirmed or corrected values with compatible analyte codes, units and sample context, and only exact numeric observations with reliable dates. Practice-specific fees and hours live on `doctor_practices`. License restrictions keep Google place payloads transient. Host roles, RLS policies, encryption key configuration and deployable migrations are implementation work for Phase 3.

## What could go wrong

- **A red flag is missed or historical text triggers a false alarm.** Test negation, timing, transcript errors, ambiguity, unsupported language and deliberate attempts to suppress escalation. Run triage before generating suggestions and request clarification when needed.
- **OCR drops a decimal or mixes a result with its reference range.** Bind each observation to page evidence, preserve both original and normalized data, and ask the user to resolve uncertainty before interpretation or graphing.
- **A plausible suggestion has no supporting evidence.** Require approved candidate IDs and valid evidence links, and serve an insufficient or unavailable result when validation fails.
- **A clinic appears as a verified clinician, or hours are stale.** Track facility and clinician identity separately, recheck registration, show freshness when known, and keep unknown fields visible.
- **Provider quotas or the map service fail.** Serve the independently sourced snapshot with coverage information. Keep list navigation, radius controls, and retry available.
- **Deletion races an OCR retry or object upload.** Recheck ownership and deletion state before generating or storing output, revoke access, and use a durable purge job and a storage lifecycle as a backstop.

Phase 2 defines OpenAPI contracts for intake, consent, results, jobs, directory search, history, deletion, feedback and administration after Phase 1 approval.
