# MediMatch · Frontend

The Next.js workspace supports email sign-in, consent choices, symptom intake and voice transcription, report upload and review, assessment results, care discovery, history and lab trends. Directory administrators can review and publish doctor profiles with an MFA-verified session.

## Run locally

1. Start PostgreSQL, the FastAPI service and the extraction worker using the [backend setup](phase-3-backend.md). For browser requests, set `MM_ORIGIN=http://localhost:3000` before starting FastAPI. Use the local SMTP inbox to receive test OTPs.
2. From the project root, run:

   ```powershell
   Set-Location frontend
   npm ci
   npm run dev
   ```

3. Open `http://localhost:3000`. Use synthetic inputs for the portfolio demo. To exercise an assessment, follow the sample input in the backend notes. Specialist centers can be searched by department, doctor type, or care need immediately after backend setup. Load the [open directory snapshot](phase-5-data.md) to enable nearby search, locality and PIN lookup without paid credentials.

Browser requests use same-origin `/api/v1` paths. Next.js proxies them to `http://127.0.0.1:8000` in local development. Set `MEDIMATCH_API_ORIGIN` in the frontend server environment to use a different backend. Keep the backend origin setting equal to the browser origin. The frontend sends the session-bound CSRF header, retries an expired access session through one shared refresh request, and keeps health inputs in memory.

Set `MEDIMATCH_SYNTHETIC_ONLY=true` in the Next.js server environment to enable the example button when the API is running in synthetic mode. Compose supplies this setting. In nearby care, type a city, area or six-digit PIN and press Enter, or choose a suggestion. Add the district or state after a comma to narrow the matches. If several locations match, select the one from which to measure distance. Eligible assessments show a doctor type with links to both directories. Review and confirm extracted values before requesting a report assessment.

Google-derived listings use Google Maps when `NEXT_PUBLIC_GOOGLE_MAPS_KEY` is set. Use a restricted Maps JavaScript key and set `NEXT_PUBLIC_GOOGLE_MAP_ID` for the deployed environment. The list remains usable when the map or its key is unavailable. Independent listings use Leaflet with map attribution. `NEXT_PUBLIC_MAP_TILES` and `NEXT_PUBLIC_MAP_ATTRIBUTION` allow a compatible tile service to be configured. Browser location and voice recording are optional.

Run `npm run types:api` after changing the [OpenAPI contract](openapi.yaml). Run `npm run typecheck` and `npm run build` before releasing the frontend.

## What could go wrong

- **The backend or OTP inbox is offline.** The dashboard still loads, and the affected form reports the failure. Keep the backend origin, SMTP settings and worker configuration consistent.
- **A report is unreadable or review becomes stale.** The upload flow explains accepted formats, shows processing or failure state, and reloads observations after a revision conflict.
- **The map, location or microphone is unavailable.** Offer searchable place names, a map pin when available, list navigation and typed symptoms.
- **A clinical assessment detects an emergency.** The frontend surfaces the call action and stops that assessment. Nationwide discovery is available separately for browsing.
- **The nationwide shortlist is sparse.** Show dated evidence and partial coverage. Directory imports and clinician verification expand coverage in Phase 5.

## Dashboard image

The built-in ImageGen tool generated [consultation.png](../frontend/public/consultation.png) from this prompt:

> Photorealistic editorial healthcare photograph for the right half of a dark teal healthcare dashboard hero. A warm, attentive Indian woman doctor in her early 30s, white lab coat over teal scrubs, small stethoscope, glasses, dark hair tied back, holding a slim tablet while talking to a patient in a muted light-sage shirt, patient seen three-quarter from behind at far right. Contemporary Indian outpatient clinic, muted deep green teal walls, diffuse daylight from vertical windows on the right, calm and credible. Mid shot, action and faces centered in the right two-thirds, dark continuous teal on the left so the image can blend into a dark background. Wide landscape crop about 3:2. Real skin and fabric texture, premium magazine photography. No text, no logos, no watermarks.
