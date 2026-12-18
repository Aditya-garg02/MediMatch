# MediMatch

**Understand medical information and find the right care across India.** MediMatch is a full-stack medical decision-support and care-navigation portfolio project. It combines structured report extraction, symptom guidance and a source-linked national healthcare directory.

**[Open the public MediMatch web app](https://medimatch-india-demo.onrender.com)** · [GitHub repository](https://github.com/Aditya-garg02/MediMatch)

The cloud service runs on Render's free plan and is accessible independently of the developer's computer. A first visit after inactivity may take longer while the service wakes up. [Free hosting limits](https://render.com/docs/free)

> Public hosting uses a free, synthetic-only portfolio mode. Explore the real public directory and built-in fictional assessments. Local development supports the full report-upload, authentication and history workflows. The project is educational and has not undergone independent clinical validation.

![MediMatch live public workspace](docs/screenshots/06-live-demo.png)

## Demo and features

The GitHub repository includes a free Render deployment configuration. The public demo is configured to start from an immutable OpenStreetMap and GeoNames snapshot so an idle shutdown or restart does not erase the directory. The local full-stack configuration provides the remaining workflows.

| Feature | Public portfolio demo | Local full-stack app |
| --- | --- | --- |
| City, locality, PIN and radius searches | Available | Available |
| Nationwide specialist and hospital search | Available | Available |
| Source evidence, directions and filters | Available | Available |
| Symptom and laboratory assessment | Built-in fictional examples | Text and report-based workflow |
| PDF/image parsing, OCR and report review | Included in source | Available |
| Email OTP, history and report deletion | Included in source | Available with configured mail |
| Voice transcription and LLM extraction | Included in source | Optional API configuration |
| Directory administration | Included in source | MFA-protected administrator account |

## Screenshots

These images were captured from the running public and local applications using public facility searches and fictional inputs. The hosted portfolio mode clearly identifies itself and offers built-in sample assessments.

| Local full-stack workspace | Live fictional assessment |
| --- | --- |
| ![Local MediMatch workspace](docs/screenshots/01-overview.png) | ![Public sample assessment and specialist recommendation](docs/screenshots/07-live-assessment.png) |

| Nearby care and PIN search | Nationwide specialist search |
| --- | --- |
| ![Nearby care](docs/screenshots/02-nearby-care.png) | ![Specialist center results](docs/screenshots/03-specialist-centers.png) |

| Report upload | Symptom entry |
| --- | --- |
| ![Medical report upload interface](docs/screenshots/04-report-upload.png) | ![Symptom entry interface](docs/screenshots/05-symptoms.png) |

## Applications and technologies used

| Technology | Purpose |
| --- | --- |
| Next.js 16, React 19, TypeScript | Responsive web app and same-origin API proxy |
| Tailwind CSS and Lucide | Interface styling and icons |
| FastAPI, Python, Pydantic | Typed REST API, structured validation, workflow orchestration |
| PostgreSQL and PostGIS | Relational data, radius queries, location indexing |
| Tesseract, Poppler, Pillow and pypdf | OCR, document processing and extraction |
| OpenAI API (optional) | Schema-validated parsing and optional voice transcription |
| OpenStreetMap, GeoNames and Leaflet | Public facility/location data and map display |
| Google Places and Maps (optional) | Live provider enrichment and map presentation |
| ClamAV and Fernet | Upload scanning and application-level encryption |
| JWT, HttpOnly cookies, email OTP, TOTP | Authentication and protected administrator actions |
| Docker, Compose, Mailpit | Reproducible local stack and local OTP test inbox |
| pytest, OpenAPI, GitHub Actions | Regression testing, shared contract and CI |
| GitHub and Render | Source control, hosting and automatic deployment configuration |

## Architecture

```mermaid
flowchart LR
    U[User browser] --> W[Next.js web app]
    W -->|Same-origin REST API| A[FastAPI]
    A --> P[(PostgreSQL + PostGIS)]
    A --> S[Validated assessment and safety rules]
    A -. Optional .-> G[Google Places / OpenAI]
    A --> O[Encrypted report storage]
    P --> Q[Background job worker]
    Q --> O
    Q --> T[OCR + file scanner]
    E[OSM + GeoNames ETL] --> P
```

The free deployment packages the browser application, API and a public-data-only PostGIS instance in one container. Fixed examples are served without a user account. The local Docker Compose stack runs the database, API, frontend, report worker and test mail relay as separate services.

## Repository structure

```text
Life_Care_Advice/
├── frontend/                   Next.js pages, components, maps and API types
├── backend/
│   ├── medimatch/               FastAPI auth, reports, clinical logic and directory
│   │   └── etl/                 Source extraction, normalization and publication
│   └── tests/                   Unit, API contract, integration and safety tests
├── db/                          Versioned PostgreSQL/PostGIS migrations
├── data/                        Licensed public directory snapshot + checksum
├── deploy/                      Local setup, smoke testing and public demo container
├── docs/                        Architecture, OpenAPI, coverage reports and screenshots
├── .github/workflows/           CI and container publishing
├── compose.yaml                Local Docker Compose services
├── render.yaml                 Free public demo hosting configuration
├── .env.example                Configuration placeholders
└── LICENSES.md                 Directory data licenses and attribution
```

## Run locally

Requirements are Git, Docker Engine/Docker Desktop with Compose, and Python 3.

```bash
git clone https://github.com/Aditya-garg02/MediMatch.git
cd MediMatch
python deploy/init_env.py
docker compose up -d --build --wait
docker compose --profile data run --rm etl
```

Open `http://localhost:3000`. Sign in with a fictional address such as `demo@example.test`, then retrieve the OTP from [Mailpit](http://localhost:8025). Use the provider setup guide for real SMTP, external AI, private storage and scanning configuration. Local development can be stopped without deleting database volumes using `docker compose down`.

For a local run of the exact public portfolio container:

```bash
docker build -f deploy/public-demo.Dockerfile -t medimatch-public .
docker run --rm -p 10000:10000 medimatch-public
```

## Data and evaluation

The December 2026 snapshot contains **77,472 published hospital and clinic listings** and **146,972 raw healthcare objects**. The public seed archive includes only public directory tables and source metadata. Its manifest lists the tables, counts and SHA-256 checksum. Contact coverage remains incomplete (6.96% phone, 3.22% website, 3.30% opening hours). OSM specialty tags and official specialty evidence are tracked separately. [Coverage comparison](docs/osm-coverage-comparison.md) · [Data refresh](docs/OSM_REFRESH.md) · [Data licenses](LICENSES.md)

Run the tests against an isolated PostGIS database:

```bash
docker compose --profile ci run --build --rm tests
python deploy/smoke.py --expect-directory-data
```

The evaluation fixtures and test suite verify software behavior and emergency routing. Their accuracy numbers do not establish clinical accuracy in real patients. See the [test plan](docs/phase-6-testing.md) and [assessment implementation](docs/assessment-and-inference-v2.md).

The deployment was tested with 157 passing backend tests and frontend type-checking. The live check verified real public PIN and city searches, Panipat urology listings, both fictional assessment routes, and refusal of personal-data submission routes. [Live deployment verification](docs/public-deployment-check.txt)

## Safety, limitations and roadmap

- Clinical outputs are possible causes and questions for a clinician. The app presents emergency guidance and avoids prescriptions and treatment instructions.
- Source evidence is shown when available. Community tags, name-based inferences and official institutional evidence have different confidence levels. Provider credentials and current details require confirmation.
- The public demo rejects personal health submissions, OTP requests and account operations at the API. The local full-stack app includes consent, private storage and deletion workflows. Real healthcare deployment requires additional independent clinical, privacy and security review.
- Planned work includes official government and medical-registry connectors, independently reviewed multilingual evaluation, more complete verified provider records and a monitored real-mode deployment.

## Technical documentation

[Architecture](docs/phase-1-architecture.md) · [OpenAPI specification](docs/openapi.yaml) · [Backend](docs/phase-3-backend.md) · [Frontend](docs/phase-4-frontend.md) · [Provider keys](docs/KEYS_SETUP.md) · [Deployment](docs/phase-7-deployment.md)

Directory data attribution © OpenStreetMap contributors (ODbL) and GeoNames (CC BY 4.0). See [LICENSES.md](LICENSES.md).
