# MediMatch · Test plan and evaluation

## Evaluation results

MediMatch was evaluated on **60 synthetic assessment cases**. The 48-case policy set covers current emergency signals, negation and history, insufficient evidence, unsupported inputs, and the synthetic suggestion fixture. The separate 12-case stress set covers typographical errors, paraphrases, mixed language, Hindi in Devanagari, and transliterated Hindi. The fixture authors wrote the expected system responses. Both sets informed engineering changes, so neither set is an independent validation cohort.

- **Policy behavior:** 48 of 48 exact matches after revision, up from 31 of 48. The prototype escalated 22 of 22 expected emergency cases, up from 10 of 22. None of the 26 other cases escalated. All three synthetic suggestion cases returned the configured condition, specialty, and evidence type.
- **Stress behavior:** 10 of 12 exact matches after revision, up from 4 of 12. The prototype escalated 6 of 8 expected emergency cases, up from 2 of 8. It missed the emergency signal in one Hindi case and one transliterated Hindi case. Both returned insufficient evidence and no suggestions. No stress case produced a routine recommendation or a false escalation after revision.
- **Clinical accuracy:** Unmeasured. The demo cases exercise one synthetic condition. These results describe engineering behavior on the supplied fixtures and cannot estimate real-world diagnosis accuracy, emergency recall, or safety across India.

The [machine-readable report](phase-6-evaluation.json) includes expected and observed outcomes and the identifiers of missed cases. The fixtures and runner are in `backend/tests`.

## Regression test coverage

The final run passed **98 tests**, including six PostGIS integration tests. The Next.js production build also passed.

- **Assessment and triage:** Emergency outcomes take precedence over demo findings and conflicting request retries. Test historical, negated, quoted, third-person, and mixed statements. Validate every result against its OpenAPI variant and confirm emergency results contain the 112 action without normal suggestion fields. Inline emergency responses omit history and persistence. [India Emergency Response Support System](https://www.mha.gov.in/emergency-response-support-system-erss)
- **Clinical rule mechanics:** Require approved catalog entries and exact symptom criteria. Check ranking, evidence provenance, specialist selection and urgency when an urgent match falls outside the five displayed suggestions. Keep unsupported-language results out of the nearby-care recommendation flow.
- **Report processing and privacy:** Reject spoofed uploads. Exercise encrypted file storage, PDF text extraction and a background worker. Check user review, stale revisions, dates and trends, cross-account access, explicit external processing consent, cache headers and deletion. Simulate altered LLM numeric output and require that the validated output match the source line.
- **Authentication and credentials:** Verify OTP single use, CSRF checks, refresh-token replay revocation and MFA. Ensure a draft doctor stays out of national search until the credential is reviewed and the profile is published. Reject concurrent edits with stale entity tags.
- **Directory and ETL:** Verify spatial radius boundaries, unknown-value filters and sorting, India-wide search independently of location, Places failure fallback, deduplication, Ladakh PIN normalization and file checksum validation. Phase 5 separately ran a full real-data import and repeat-publication check.
- **Contract:** Validate the OpenAPI document, the registered FastAPI route set, the examples and representative security declarations. Type-check the frontend against generated API types.

## Repeat the checks

Install `backend/requirements-test.txt` in the project environment. Run the following from the project root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-test.txt
Set-Location backend
..\.venv\Scripts\python.exe -m pytest -m "not integration"
..\.venv\Scripts\python.exe -m tests.assessment_eval --output ../docs/phase-6-evaluation.json
```

Set `MM_TEST_DATABASE_URL` to a **fresh, disposable PostGIS database** and run `python -m pytest` from `backend` to include integration. The fixture applies the repository migrations and refuses a database with existing application tables. It uses synthetic records and an in-memory email inbox. Keep this variable separate from the application database URL. Run the unit checks, the disposable PostGIS suite, and `npm run build` for release candidates.

The integration run uses the PostgreSQL-compatible PGlite test runtime with PostGIS. The planned deployment smoke test should run against the selected PostgreSQL/PostGIS image or hosted database, with a separately configured test bucket and sandbox email service. Tests mock external extraction and Places failures. Live Google Maps, Tesseract on a representative document set, hosted OTP, object-storage permissions, and external transcription still need environment validation. Phase 4 verified the main local browser flow.

### Browser and deployment checklist

- Test keyboard navigation, focus in modal dialogs, the visible emergency call action, narrow and wide layouts, browser location denial, unknown area, directory outage, and results with missing listing fields.
- Exercise mobile microphone permission denial and browser-recorded audio with a configured test transcription account. Confirm consent withdrawal prevents further vendor requests.
- On the selected PostGIS and private object storage, verify owner isolation, object lifecycle behavior after worker restarts, retention sweeps, database backup restore and deletion replay.
- Start with a new database, apply every migration, import the licensed directory and verify sample regional searches. Simulate a failed refresh and confirm the previous snapshot still serves queries.

## Clinical validation required before live assessments

1. Define intended users, supported languages and modalities, the urgency categories, the conditions covered, and the expected response when evidence is missing. Use an independent set representative of the Indian settings where MediMatch would be used. Keep material used to tune wording or rules out of the test set. Use the MIMIC demo dictionary only for parser terminology coverage.
2. Have two independent clinicians label urgency, acceptable specialist routing, and any supported condition candidates using the agreed reference standard. Resolve disagreements separately and report original reviewer agreement. Include report-only, symptom-only, and combined cases with messy inputs, translation and transcription errors. Keep the system version, clinician labels and evaluation protocol fixed before running the holdout. [External clinical validation guidance](https://www.bmj.com/content/384/bmj-2023-074820.long) · [FDA guidance on independent evaluation data](https://www.fda.gov/science-research/fda-and-super-intelligence/fda-digital-health-and-artificial-intelligence-glossary-educational-resource)
3. Report emergency sensitivity, the missed emergency count, over-escalation among non-emergency cases, and the severity of each error. For eligible suggestions, report top-1 and top-3 agreement, the denominator including cases where the system abstains, and agreement on specialty and urgency. For OCR, report field-level correctness for analyte, value, units, reference range and flag. Report results by language, input modality and site with denominators and confidence intervals. Evidence grades are categorical. Report calibration only if probabilities become part of the product. [TRIPOD+AI](https://www.bmj.com/content/385/bmj-2023-078378)
4. Predefine the clinical acceptance criteria and sample size with clinical reviewers. Review safety-critical failures before launch and rerun independent evaluation when rules, languages, model providers, or the intended population change. The two language-related misses in Phase 6 remain open for live use. [NICE evidence standards for digital health](https://www.nice.org.uk/what-nice-does/digital-health/evidence-standards-framework-esf-for-digital-health-technologies)

## What could go wrong

- **The test corpus mirrors the rules too closely.** Reuse fixed engineering examples to catch regressions. Evaluate new wording, languages and real workflows with independently reviewed holdout data.
- **A safety phrase has an unclear subject, time or translation.** Withhold suggestions on ambiguous inputs and keep emergency access visible. Expand evaluation before enabling additional languages.
- **A claimed finding lacks source evidence.** Reject mismatched structured output and revisit a representative set of low-quality scans.
- **A hosted dependency behaves differently from its test substitute.** Run representative smoke tests on the actual database, worker, storage, email and map configuration before a public release.
