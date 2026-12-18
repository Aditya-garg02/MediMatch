# Assessment and specialty inference update

## Implemented behavior

The quick assessment runs offline in real mode with emergency screening first.
It returns up to three sourced candidates, a specialist, urgency, matched
symptoms, tests to discuss, warning signs, and up to three follow-up questions.
The score measures weighted symptom overlap. It is uncalibrated and requires
clinical review.

The detail endpoint streams structured events after the quick response.
Language model extraction is optional and requires external-processing consent.
It accepts only known symptom features and exact affirmative source quotes.
Provider failure preserves the quick response. The provider has no role in
creating conditions or provider directory records.

The engine has 103 symptom patterns and separate lab patterns. The new pattern
references link to the official MedlinePlus export. Existing NHS pattern links
remain in the original catalog. All active patterns require clinical review.
The downloaded MedlinePlus bundle contains 1,017 reference topics, including
symptoms and procedures. It contributes zero active scoring rules until the
ICD, symptom, specialist, red-flag and urgency mappings are reviewed. The
requested 400-condition assessment catalog is outstanding.

The language module contains Hindi/Hinglish anchors and generated conversational
phrase variants. Its 500+ phrase count includes prefixes such as “mujhe”.
It does not represent 500 independently reviewed translations.

Reports preserve user confirmation. Printed reference ranges can supply high
and low flags when the printed abnormal flag is missing. HbA1c, creatinine,
ALT/SGPT, haemoglobin and TSH have specific navigation patterns. A scanned
report still needs OCR and user review before assessment.

## Facility evidence

Run the inference over every published OSM facility. Preserve explicit OSM
and clinic-supplied tags. Each new tag stores its method, matching name text,
source URL, confidence, version and observation date. Inferred departments
appear as search leads requiring confirmation. Generic “multispecialty” names
receive no unsupported departments.

The first run tagged 17,693 of 72,382 facilities (24.44%). Further corrections
exclude orthodontic clinics from orthopaedics and addiction rehabilitation
from physiotherapy. See the current coverage JSON for the final counts by state.
The requested 40% coverage target remains unmet.

## Verification

- Run `docker compose --profile ci stop test-db`, then
  `docker compose --profile ci run --build --rm tests`. The test database is
  disposable. Production data remains in its separate persistent volume.
- Run `docker compose --profile ci run --rm tests python -m tests.evaluate_decision_support`.
  The 300 synthetic cases include 100 existing vignettes, 150 phrasings of 25
  routing concerns and 50 emergency phrasings. Urgency accuracy is measured on
  the 150 newly labeled routing phrasings. These are engineering regression
  metrics and do not measure clinical accuracy on patients.
- Run `python deploy/smoke.py --expect-directory-data`. This checks the running
  app, local inbox OTP, consent, five symptom routes, streamed details, PDF
  extraction, review, assessment and test-account deletion.
- Run `docker compose --profile data run --rm etl python -m medimatch.etl infer-specialties --snapshot /seed/india-fb8cf29a060ffe1a`.
  Use the available published bundle directory when its name changes.
- In the app, try burning urination, blurred vision, back pain, knee pain,
  sports injury, skin rash, and “पेशाब में जलन”. Search Yamunanagar for
  ophthalmology with provider type All providers and clear unsupported filters.

The loopback smoke run measured 16–19 ms for the five assessment HTTP requests.
Windows's IPv6 connection fallback added about two seconds when the test used
`localhost`. The test client now connects over IPv4 while preserving the
configured Origin header. Hosted and mobile latency remain unmeasured.

## Keys, accounts and costs

- Offline rules, local Tesseract OCR, GeoNames and OSM inference require no paid
  API account. MedlinePlus's reusable export requires attribution. Its health
  topic summaries are public domain.
- Optional model extraction needs an OpenAI API project with billing and
  `MM_OPENAI_KEY`. Set `MM_EXTRACTION_MODEL` to an accessible model supporting
  Chat Completions and structured JSON. A current example is
  `gpt-6.1-terra`. API access is separate from ChatGPT subscription access.
  No model key is configured in this installation, so live provider extraction
  has not been tested. At the published USD 1 input / USD 5 output per million
  tokens, 1,000 calls averaging 4,000 input and 250 billable output tokens cost
  about USD 5.25. Reasoning tokens, retries, report parsing and longer inputs
  can increase the bill. Set project budgets and usage limits.
- Live Places needs Google Cloud billing, Places API (New) and a restricted
  `MM_GOOGLE_PLACES_KEY`. Maps JavaScript needs a separate referrer-restricted
  `NEXT_PUBLIC_GOOGLE_MAPS_KEY`. Eligible India billing has 7,000 free monthly
  calls per applicable Enterprise search SKU and the details SKU used here.
  At one search and one details request per 1,000 users, those calls fit the
  respective free caps. Hosting, maps, taxes and extra use are separate.
- Google display content remains live under the existing Places policy
  implementation. The requested 7–14-day cache of names, reviews and phone
  numbers requires different licensing.

Sources checked on 27 November 2026

- [MedlinePlus reusable XML](https://medlineplus.gov/xml.html)
- [MedlinePlus content permissions](https://medlineplus.gov/about/using/usingcontent/)
- [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
- [Google India pricing](https://developers.google.com/maps/billing-and-pricing/pricing-india)
- [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies)

## Failure handling and remaining work

- Missing or ambiguous symptoms produce a specific request for context and
  explain why a general physician may be appropriate.
- A model timeout leaves the quick result available. With no key, offline
  extraction continues. Live language-model quality still requires evaluation.
- Printed lab ranges vary with method, age and clinical context. Preserve
  the original values and have the user confirm OCR before interpreting them.
- Names can mislead. The stored method and matching text let an administrator
  inspect each inferred specialty. Import authorized department data to improve
  coverage beyond the name evidence.
- The 400-condition catalog, 40% facility target, clinically independent
  evaluation and hosted latency measurement remain outstanding.
- Automatic approval review blocked a bulk NHS link audit because it
  interpreted the site's crawler rules as prohibiting the audit. The new
  pattern URLs were instead matched to the licensed MedlinePlus export.
