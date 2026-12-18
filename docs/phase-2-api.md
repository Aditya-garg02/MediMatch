# MediMatch · Phase 2 API contract

[OpenAPI 3.1.1 specification](openapi.yaml)

All routes use `/api/v1` under the browser app's origin. The contract covers the intended backend and frontend integration, including public directory browsing across all Indian states and union territories.

Version 0.2 includes separate nationwide specialist discovery. Use `GET /directory/care-needs` to resolve a supported care need, then query `GET /directory/specialist-centers` with a care need or a specialty code. The nationwide search takes no patient location and returns dated source evidence.

## Client flow

1. Exchange an email OTP for a session. Read the privacy notice and record consent for intake processing, optional history, and optional external processing. Send the session-bound CSRF value on authenticated writes. Directory admins complete an additional factor before editing or reviewing records.
2. Submit current safety answers. Render the emergency action first when the API returns `emergency`, and end intake for that submission. A `clarify` result asks for more context. Only `continue` issues a short-lived intake receipt. Keep the emergency action available from the landing page during an outage.
3. For voice input, submit a supported recording and ask the user to confirm or edit its transcript before assessment. For files, upload to `POST /reports`, poll the returned report URL, review the extracted values, and submit the returned report revision when creating an assessment.
4. Submit the assessment. The server reruns triage on submitted evidence before any suggestion work. An emergency returns synchronously. A queued assessment returns `202`, a poll URL, and a suggested delay. Successful suggestions include evidence links and evidence strength. Render the disclaimer on each typed assessment result.
5. Resolve a city, village, area, or six-digit PIN code in India, or use a map pin or browser location. Send the search center and 1–50 km radius to the directory. Use the returned map mode and attribution. Fetch available reviews on demand and keep facility ratings on the facility.
6. Show saved reports and trend series only when history consent permits. Report deletion immediately removes access and schedules storage cleanup. Account deletion also revokes sessions. Pending cleanup status for account erasure is internal and the initial API response acknowledges the request.

## Contract choices

- **Private data.** Cookie-authenticated subject ownership is checked independently on every report, observation and assessment. Unowned direct reads return a generic `404`. Return `Cache-Control: no-store` for health, authentication and privacy responses. Use request bodies for precise search coordinates and scrub them from logs, tracing and analytics.
- **Validation.** Strict schemas distinguish intake modalities, observation review actions, directory entry types, and emergency and non-emergency payloads. Service validation must enforce source provenance, consent, evidence ownership, sequential ranks, freshness, decimal parsing and model safety. Use `application/problem+json` for errors and omit submitted health content from error details.
- **Retries.** Upload, assessment creation, feedback and doctor creation require an idempotency key. Persist deduplication state only as long as needed for retries, recheck access on replay, and use the original key for the same logical payload. Report revision checks and doctor ETags protect against stale edits.
- **Directory coverage.** `no_listings`, `no_filter_matches`, and `sources_unavailable` are separate outcomes. A filtered search may return no verified doctors while a facility search still finds results. Coordinates are validated against the service region in the application. The app selects an attributed map for returned data and preserves a list-only mode.
- **Implementation dependencies.** Phase 3 needs migrations for report revisions, idempotency, admin MFA and review versions in addition to the Phase 1 reference schema. Persist source-specific hours and assessment evidence snapshots where needed. Phase 5 supplies the India-wide facility dataset, locality lookup fallback, and authorized clinic imports.
- **Launch defaults.** The contract uses `en-IN`, a 15 MiB / 20-page report limit, and a 10 MiB / 60-second audio limit. Limits are adjustable before implementation. Hosted deployments handle consumer email and model credentials server-side.

## What could go wrong

- **A response has both an emergency action and suggestion fields.** The emergency variant rejects extra keys. The service also runs an independent safety gate and checks the rendered emergency state.
- **An upload is retried mid-processing, or a user reviews an outdated extraction.** Reuse the idempotency key, poll the same resource, and reload its observations after a revision conflict.
- **An outpatient listing has a missing or outdated field.** Mark it unknown, expose source availability and attribution, and offer a wider search or a facility search.
- **A raw report or transcript leaks into logs or caches.** Redact before logging, omit input values from problem details, send no-store headers, and cover authorization and deletion in integration tests.
- **An admin tries to publish an unchecked credential.** Separate profile editing and credential review, require admin MFA, and enforce the publishing prerequisites in the service.

Phase 3 implements the FastAPI backend after approval.
