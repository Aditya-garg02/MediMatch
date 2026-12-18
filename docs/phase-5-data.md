# MediMatch · Directory data and imports

## Open data available now

- **Facilities.** The Humanitarian OpenStreetMap Team publishes an India health-facility extract derived from Geofabrik’s OpenStreetMap data. MediMatch uses the prefiltered GeoJSON archive. It includes stable OSM object IDs and is roughly 9.5 MB to download. The imported snapshot dated **9 October 2026** produced **72,382** named, located facilities, including **51,279 hospitals** and **21,103 clinics**. Administrative labels were missing for some facilities. A spatial search can still return those facilities. [HOT source report](https://production-raw-data-api.s3.amazonaws.com/ISO3/IND/health_facilities/hotosm_ind_health_facilities_report.html) · [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
- **Location lookup.** The India GeoNames gazetteer produced **549,023** usable locality records. The postal export provided **155,542** located postal records across **19,238 distinct PIN codes**. The gazetteer covers all 36 states and union territories. A PIN may resolve to several post offices and an approximate search center. Some GeoNames postal records for Leh and Kargil retain an older administrative label. The importer uses the explicitly named district to assign those records to Ladakh. [GeoNames gazetteer](https://download.geonames.org/export/dump/readme.txt) · [GeoNames postal data](https://download.geonames.org/export/zip/readme.txt) · [Ladakh Gazette](https://egazette.ladakh.gov.in/WriteReadData/2026/1820.pdf)
- **Evaluation terminology.** The MIMIC-IV Demo v2.2 laboratory dictionary produced **1,618** lab labels with item, specimen and category metadata for OCR and normalization tests. Its source manifest credits the authors and license. This dictionary has no patient or encounter rows. Symptom-to-condition evaluation needs a separate clinician-reviewed case set. [PhysioNet lab dictionary](https://physionet.org/content/mimic-iv-demo/2.2/hosp/d_labitems.csv.gz) · [MIMIC demo license](https://physionet.org/content/mimic-iv-demo/view-license/2.2/)

The normalized open files are saved together under `.medimatch-data/india-*/`, with source dates, SHA-256 checksums, regional counts, and attribution in the manifest and license notice. The PhysioNet terminology is under `.medimatch-data/clinical/`. Public downloads can be recreated automatically. Git ignores these generated artifacts so the repository stays small.

### Data handling

The facility importer accepts records explicitly tagged hospital or clinic, validates name and coordinates, and picks an interior representative point for polygon features. Exact OSM IDs are deduplicated. Matching name, type, address and region within 25 meters can share a facility record, while each source ID is retained. Location records retain source identity and administrative context so duplicate place names can be disambiguated. Map specialty tags are limited to the supported taxonomy and displayed as map data.

Publication loads rows into temporary tables, checks completeness and freshness, then updates the current directory in one transaction. An advisory lock serializes publication. Stable source IDs make refreshes repeatable. Source rows absent from a healthy replacement are retired from nearby search. The importer rejects a snapshot that is older than the current version, loses over 20% of accepted rows, or loses over 35% of a region that previously had at least 100 rows. Failed validation or loading leaves the previously published directory intact.

Google Maps-derived content stays in the request path for details, ratings, reviews and hours. The bulk import keeps OSM, GeoNames and permissioned clinician data separately identified. If distributing the OSM-derived data, retain the attribution, provide the required ODbL notices, and make the derivative data available under the license terms. Use per-licensor attribution for the separate locality and public sources. [OpenStreetMap attribution guidelines](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines) · [Google Places policies](https://developers.google.com/maps/documentation/places/web-service/policies)

## Run and refresh

Install the ETL dependencies and apply [the database migrations](phase-3-backend.md) in order. Run each command below from the project root. Point `MM_DATABASE_URL` at the intended PostGIS database and use a dedicated importer role with the required table privileges.

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-etl.txt

# Fetch and validate the open snapshots, then publish them together.
.\.venv\Scripts\python.exe -m medimatch.etl refresh

# Alternatively, publish a prepared snapshot without downloading the source files again.
$snapshot = Get-ChildItem .medimatch-data -Directory -Filter 'india-*' |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
.\.venv\Scripts\python.exe -m medimatch.etl publish $snapshot.FullName

# Fetch only the open evaluation terminology.
.\.venv\Scripts\python.exe -m medimatch.etl mimic-lab-dictionary
```

Use `collect` to prepare files without writing to a database. Pass `--cache` or `--output` to choose storage paths. Keep raw cache files and the last published normalized bundle in deployment storage. Use `overpass-check` for a bounded operator spot check at a public location. User-facing requests use PostGIS and never send search coordinates to a public Overpass instance. [Overpass usage guidance](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html)

### Refresh schedule

- **Open directory:** Mondays at **09:30 IST**. Set cron to `0 4 * * 1` on a UTC host and run `python -m medimatch.etl refresh`. Alert the operator on a nonzero exit or when the OSM source date has not advanced for 60 days. A successful job can return `unchanged` for a source.
- **Partner feeds:** Import on authorized deliveries, with a weekly check for updates. Keep the last accepted result when no new delivery is available. Run `python -m medimatch.etl partner-schema` for the format and `python -m medimatch.etl partner /path/to/feed.json` to import. Each feed records a permission reference and links to public evidence. Clinicians enter as drafts. A changed profile goes back for review, and an explicitly withdrawn entry becomes unpublished.
- **Credential freshness:** On the first day of each month, run `python -m medimatch.etl verification-due --within-days 30`. Review registration and practice affiliation against the appropriate council and public clinic evidence. The admin MFA workflow records the decision and publishing status. Public registry lookups are for verification. This pipeline uses permissioned submissions for bulk clinician data. [NMC Indian Medical Register](https://nmc.org.in/information-desk/indian-medical-register)
- **Clinical terminology:** Pin the WHO release and update deliberately after review. Use `python -m medimatch.etl icd11 --release YYYY-MM CODE...` with explicit MMS stem codes. Code, official title, URI and release are stored as draft terminology. A terminology import does not approve a clinical rule. [WHO ICD API](https://icd.who.int/icdapi/) · [WHO license](https://icd.who.int/docs/icd-api/license/)

The schedule is ready to configure on the deployment host. This phase did not install a persistent scheduler on the workstation.

## Accounts and free options

- **Open directory, PIN lookup and MIMIC Demo lab dictionary:** No account or API key is needed. The bundled snapshot works on local PostgreSQL/PostGIS. Use a policy-compliant tile service for the published app. [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/)
- **Optional Google enrichment:** Create a Google Cloud project with billing. Enable **Places API (New)** and create an API-restricted backend key for `MM_GOOGLE_PLACES_KEY`. Enable **Maps JavaScript API** and set a referrer-restricted browser key in `NEXT_PUBLIC_GOOGLE_MAPS_KEY`. Set `NEXT_PUBLIC_GOOGLE_MAP_ID` for your deployed map. Eligible India billing currently includes 35,000 monthly billable events for Nearby Search Pro, 7,000 per applicable Enterprise SKU, and 70,000 Dynamic Maps loads. Request fields such as hours and reviews affect the SKU. [India pricing](https://developers.google.com/maps/billing-and-pricing/pricing-india) · [Google billing and eligibility](https://developers.google.com/maps/billing-and-pricing/india)
- **Optional WHO ICD terminology:** Register for WHO ICD API access and set `MM_WHO_ICD_CLIENT_ID` and `MM_WHO_ICD_CLIENT_SECRET`. The directory and report workflows work without this account. [WHO registration and authentication](https://icd.who.int/docs/icd-api/API-Authentication/)
- **App sign-in and optional model services:** Use Mailpit locally. For hosted OTP, use a transactional email account such as Resend, verify a sending domain, and configure the `MM_SMTP_*` settings. Resend lists 3,000 monthly and 100 daily emails on its free transactional plan. Configure `MM_OPENAI_KEY` and an extraction or transcription model only if those services are enabled. Model use is metered. [Resend pricing](https://resend.com/pricing?product=transactional)

## What could go wrong

- **A source is delayed, incomplete, or unavailable.** Retain the last published snapshot and show its date. Inspect the source manifest before overriding a coverage alert.
- **Different providers share a name, or two systems describe the same clinic.** Keep distinct source identities. Merge only precise OSM duplicates. Review ambiguous links manually.
- **A PIN covers a large area or an office has a displaced coordinate.** Show the available locality choices and offer location or a map pin. Confirm directions with the actual provider.
- **A verified doctor is missing.** Clinic feeds require permission and review before publishing. Nearby facility search and the independently sourced specialist-center shortlist remain available.
