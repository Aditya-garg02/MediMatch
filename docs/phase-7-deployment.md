# MediMatch · Deployment

## Free public portfolio deployment

The checked-in [Render Blueprint](../render.yaml) deploys a single free web service in Singapore. It builds [a public-demo container](../deploy/public-demo.Dockerfile) with Next.js, FastAPI and a local PostGIS instance that is initialized during the image build using the licensed [public-data manifest](../data/public-directory.json). This avoids a free managed database that expires after 30 days. A cold start uses the immutable seed, including nationwide locality and specialty coverage, with no dependency on the developer's laptop. Personal reports, email OTP, account operations and arbitrary symptom submissions are disabled in this deployment. Users can run the fixed fictional assessment examples and search public healthcare listings.

Free hosting can sleep after inactivity, share monthly usage limits, and restart without notice. Open the [public MediMatch app](https://medimatch-india-demo.onrender.com) and use `python deploy/check_public_demo.py https://medimatch-india-demo.onrender.com` to validate the public site. A verified mailing provider, durable data storage, and independently reviewed clinical and privacy safeguards are needed for a real patient-facing release. [Render free service limits](https://render.com/docs/free)

## Run the portfolio demo locally

Use Docker Desktop or Docker Engine with Compose, plus Python 3 for the environment generator and smoke check. The PostGIS container uses the project's PostgreSQL 17 and PostGIS 3.5 image tag for Linux AMD64. Docker Desktop can emulate it on ARM hosts. Run the commands from the project root. [PostGIS image notes](https://github.com/postgis/docker-postgis)

```powershell
python deploy/init_env.py
docker compose up --build --wait
docker compose --profile data run --rm etl
```

Open MediMatch at `http://localhost:3000`. Use a made-up address such as `demo@example.test`, then follow the link on the sign-in screen to the local Mailpit inbox at `http://localhost:8025`. The compose setup delivers all sign-in codes to Mailpit. Hosted email delivery uses the SMTP setup below. Use the synthetic report or symptom example from [the backend guide](phase-3-backend.md). Nearby care uses the imported directory. The national specialist directory includes department and doctor-type search with source-linked hospital listings.

The ETL container uses the newest bundle in the workspace’s `.medimatch-data` directory when available. A fresh checkout without a bundle fetches the public source files automatically. The importer validates freshness and checksums before publishing. Use `docker compose --profile data run --rm etl python -m medimatch.etl refresh` to fetch the latest published source data later. [Dataset sources and refresh schedule](phase-5-data.md)

The environment generator creates `.env` from [the sample](../.env.example) with a random PostgreSQL password and new signing and encryption keys. It preserves an existing file. Keep these values stable across restarts. Keep the encryption key with the backups needed to decrypt stored reports. Use `localhost` consistently. If you change the public port, set both `MEDIMATCH_HTTP_PORT` and `MM_ORIGIN` to match. The web and inbox ports bind to loopback. The API, SMTP and database ports stay on the Compose network. [Compose environment handling](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)

### Check, stop and update

```powershell
python deploy/smoke.py --expect-directory-data
docker compose ps --all
docker compose logs --tail 60 api worker migrate
docker compose down
```

`docker compose down` keeps the named volumes. The next start reuses directory data and encrypted report objects. Before upgrading, back up the database, object data and keys together. Rebuild images with `docker compose up --build --wait`. The migration service applies each pending migration with a checksum and transaction. It stops on a changed applied migration or a database initialized with the older manual SQL process. Keep such an environment on its existing migration path, or use a fresh database for this Compose demo. [Compose dependency conditions](https://docs.docker.com/compose/how-tos/startup-order/)

The smoke check uses only loopback hosts, a generated PDF and a disposable account. It verifies the web proxy, OTP, consent, emergency screening, upload, the worker, and the assessment. Add `--expect-directory-data` after the directory import. Omit it in clean CI environments. To run the full backend suite in Docker, run `docker compose --profile ci run --build --rm tests` in a separate Compose project. Before repeating the suite in that project, run `docker compose --profile ci stop test-db` to clear the dedicated test database's temporary storage.

Local verification passed all 98 backend tests against PostGIS, the end-to-end smoke check with 72,382 imported facility records, and a separate Tesseract check on a synthetic PNG. The GitHub Actions workflow passed static validation. Registry publication and Render deployment still need live verification.

## Send sign-in codes to Gmail and other inboxes

The default Compose stack keeps email in Mailpit. To deliver to external recipients, configure a sending account. With Resend, verify a sender domain, create a sending API key and set these values in your ignored `.env` file. [Resend SMTP setup](https://resend.com/changelog/smtp-service) · [Resend domain verification](https://resend.com/docs/dashboard/domains/introduction)

```dotenv
MM_SMTP_HOST=smtp.resend.com
MM_SMTP_PORT=587
MM_SMTP_SENDER="MediMatch <auth@your-verified-domain.example>"
MM_SMTP_USERNAME=resend
MM_SMTP_PASSWORD=YOUR_SENDING_API_KEY
```

For personal testing with an eligible Gmail sending account, use `smtp.gmail.com` on port 587, your full Gmail address as both the SMTP username and the sender address, and a Google App Password from an account with 2-Step Verification. Keep the App Password or provider key in the ignored environment file and out of chat. [Google SMTP configuration](https://support.google.com/a/answer/176600) · [Google App Passwords](https://support.google.com/accounts/answer/185833)

```powershell
docker compose -f compose.yaml -f compose.smtp.yaml up --wait
```

For an existing Compose project, keep its project name, environment file and published ports. The override enables STARTTLS and changes the sign-in screen to direct users to their email provider. Request a new verification code and use the provider's delivery logs if it does not arrive. To return to the local inbox, run `docker compose -f compose.yaml up --wait` with the same project settings.

## CI and image delivery

[The GitHub Actions workflow](../.github/workflows/containers.yml) validates Compose, runs the backend suite against PostGIS, builds both images and runs the smoke check. A version tag such as `v0.1.0` publishes version and commit tags to GitHub Container Registry after verification. The default web image points at `http://api:8000` on the Compose network. For a different host, set the repository variable `MEDIMATCH_API_ORIGIN` to the private API URL before tagging, or build the web image on that host with the appropriate build argument. `NEXT_PUBLIC_*` map settings are browser-visible and applied at build time. Server keys belong in runtime secrets. [GitHub container publishing](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images) · [Next.js deployment](https://nextjs.org/docs/app/getting-started/deploying)

## Hosted demo on Render

Use a Render account and PostgreSQL plan that supports your storage and connection requirements. Run the web, private API, database and worker in the same region. Host the synthetic portfolio demo behind an access gate, and use the same public HTTPS origin for the web app and the proxied API. The local Mailpit inbox is only for the loopback setup. [Render service types](https://render.com/docs/service-types) · [Render private networking](https://render.com/docs/private-network)

1. **Database.** Create Render PostgreSQL and enable PostGIS if needed. Store the database connection string as `MM_DATABASE_URL` and configure verified TLS for hosted connections. Use a migration role with DDL privileges, plus separate runtime and import roles with the minimum grants their service needs. Run `python -m medimatch.migrate` as a pre-deploy step on the migration role. [Render PostgreSQL extensions](https://render.com/docs/postgresql-extensions) · [Render pre-deploy commands](https://render.com/docs/deploys)
2. **API and worker.** Deploy `backend/Dockerfile` from the repo root or the packaged backend image. Use the image's API command on a private service with port 8000. Use `python -m medimatch.worker` as the background worker command. Give both the same encryption identity and private object bucket. Set `MM_S3_BUCKET` and, if needed, `MM_S3_ENDPOINT_URL`, and use the storage provider's workload credentials. Use an HTTPS object-storage endpoint and authorize only the bucket access required to store, retrieve and purge application objects. [Render Docker deployment](https://render.com/docs/docker) · [Render background workers](https://render.com/docs/background-workers)
3. **Authentication.** Set `MM_ORIGIN` to the public web URL, plus `MM_SIGNING_KEY`, `MM_ENCRYPTION_KEY`, `MM_SECURE_COOKIES=true` and `MM_SYNTHETIC_ONLY=true`. Configure the `MM_SMTP_*` variables for a verified sending domain and STARTTLS. Keep public demo identity separate from any real clinical environment.
4. **Frontend.** Deploy the web Dockerfile or packaged web image as the public web service on container port 3000. Set the build-time `MEDIMATCH_API_ORIGIN` to the actual private Render service URL, including port 8000. Set the public frontend origin in the API runtime exactly as users see it. Keep browser requests on `/api/v1` to preserve cookie and CSRF behavior. If pulling private registry images, configure the host's registry credential for image pulls.
5. **Directory.** After migrating, run `python -m medimatch.etl refresh` once with the importer role. Configure a Render cron job with `0 4 * * 1` UTC for weekly refreshes at 09:30 IST. Keep the published snapshot in the database even if a scheduled fetch fails. Import authorized clinic feeds independently. [Render cron jobs](https://render.com/docs/cronjobs)
6. **Release checks.** Confirm HTTPS, private API reachability from the web service, the worker's bucket access and purge behavior, connection limits, OTP delivery, browser cookies, and regional directory results. Validate live map and voice settings only if enabling those integrations. Restore a test backup and verify deletion handling before relying on backups.

Phase 6 left Hindi and transliterated Hindi emergency cases unresolved. Keep this deployment for synthetic reports and vignettes. Real report processing requires independent clinical validation, validated language coverage, authenticated encryption on internal links, a scanning and sandboxing strategy, owner isolation at the data layer, and tested lifecycle and backup deletion behavior. [Phase 6 safety evaluation](phase-6-testing.md)

## What could go wrong

- **The Docker engine is unavailable or a port is occupied.** Start Docker Desktop and verify Linux containers are available. Update the port and browser origin together, then rerun the smoke check.
- **Migrations stop during an update.** Inspect the migration service logs. The runner rolls back the failing migration, preserves previous applied versions, and reports changed checksums or insufficient permissions. Restore a compatible backup if rolling back a schema-changing release.
- **The worker can reach the database but cannot open reports.** Verify the API and worker share the local report volume or use the same private bucket and encryption keys.
- **OTP or authenticated requests fail behind the proxy.** Check the configured origin, secure cookies, forwarded HTTPS host, SMTP credentials and same-origin routing. Use the local inbox when testing Compose.
- **The scheduled import fails.** Keep serving the previous directory snapshot and inspect the source date, manifest and importer output before retrying.
