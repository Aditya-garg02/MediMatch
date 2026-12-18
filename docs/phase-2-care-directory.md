# MediMatch Phase 2 — India care directory

The source-linked catalog covers specialist campuses and departments. Use “Nearby care” for mapped facilities and published clinician practices within a radius. Use “Across India” for documented services without a radius. Assessment results open either search with the recommended specialty selected.

## Data sources and accounts

- OpenStreetMap facilities and GeoNames cities and PINs use the existing licensed import. They require no API key. The importer keeps source IDs, checks coverage and checksums, and publishes atomically into PostGIS. Overpass is an operator spot-check tool. [Source and refresh details](phase-5-data.md)
- Government and hospital department evidence is reviewed from the published source and recorded in the catalog. NABH scopes are checked against the specific campus and specialty. The accredited view requires a current certificate and recent evidence. It does not measure treatment outcomes. Certification, empanelment and accreditation are separate statuses. [NABH directory](https://nabh.co/find-a-healthcare-organisation/)
- Optional live Google listings require a Google Cloud project with billing, Places API (New), and a server-side key in `MM_GOOGLE_PLACES_KEY`. Restrict the key to Places API and the backend’s egress IP where available. A separate browser-referrer-restricted Maps JavaScript API key in `NEXT_PUBLIC_GOOGLE_MAPS_KEY` and an optional map ID in `NEXT_PUBLIC_GOOGLE_MAP_ID` supply the Google map. Read the SKU-specific India free caps before enabling the key. Search masks include fields billed at different tiers. Google listing details are live, outside the bulk ETL. [Places setup](https://developers.google.com/maps/documentation/places/web-service/get-api-key) · [India pricing](https://developers.google.com/maps/billing-and-pricing/pricing-india) · [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies)
- To expand ABDM coverage, onboard with the National Health Authority and use the authorized HFR API or a permissioned export. No ABDM credentials are required for the shipped directory. An HFR identity proves registry inclusion. Verify each department or service independently. [ABDM HFR](https://facility.abdm.gov.in/) · [ABDM integration guidance](https://abdm.gov.in/strapicms/uploads/HIP_HIU_Guidelines_f85df336ec.pdf)
- Use the National Medical Commission or the relevant state medical council to verify registration and a separate practice source to verify affiliation. Import permissioned clinic feeds as drafts and publish only after admin review. Request an approved feed or export from directory owners before any bulk integration. [NMC National Medical Register](https://nmr.nmc.org.in/search-doctor)

## Refresh and quality

Run the following from the project root. Bootstrap publishes a checked local bundle if available. Schedule the open refresh monthly in the deployment's job scheduler. Run the catalog audit weekly and after any catalog edit. No scheduler is provisioned on the workstation.

```powershell
docker compose --profile data run --rm etl
docker compose --profile data run --rm etl python -m medimatch.etl refresh
docker compose --profile data run --rm etl python -m medimatch.etl specialist-audit
```

A reviewer adds a dated source to `care_catalog_verified.json` when a campus or service changes. Only join an OSM record after matching the name and campus address. Recheck certificate validity and specific clinical scope. Leave missing values empty. The dashboard reports missing fields, stale center evidence, and fuzzy name matches in the same postal area for manual duplicate review. Existing OpenStreetMap imports automatically merge only strong name, address and location matches; aliases retain their OSM IDs. A source check date records when the evidence was reviewed. Map source dates are snapshot dates. Certificate sorting does not estimate clinical quality.

The national catalog is delivered with the application. Changes to the reviewed records publish with the next API build. Authorized HFR bulk imports, nationwide NABH/NABL coverage and live state-council feeds require source access and are not connected. The directory has partial specialist and clinician coverage. Filtered nationwide results use curated hospital records so an unavailable field never qualifies a listing.

## Verify on the app

1. In Nearby care, submit `201014` and `Yamunanagar` with device location disabled. Pick the intended locality if several are shown. Confirm results use the stated radius.
2. In Across India, search Urology, Dermatology, Ophthalmology and Kidney transplant. Inspect the campus evidence and compare them across specialties.
3. Select Top centers by NABH accreditation for Urology, then filter Kerala and Alappuzha. The Sahrudaya campus should match its linked certificate. For Ophthalmology, the Noombal campus certificate applies to that campus.
4. Search Urology with PIN `751019` and PM-JAY selected. The AIIMS Bhubaneswar listing should link the hospital's PM-JAY guidance. Confirm package eligibility with the facility.
5. Search Kidney transplant, select the JIPMER campus and check the map. Markers require a matched OSM location in the imported snapshot. Unmapped listings still have a Maps link.
6. Open Nearby care or Across India from a synthetic assessment. Confirm the specialty is prefilled. In an unserved area, widen the radius or switch to Across India. An empty verified-doctor search can be expected before permissioned clinician records are reviewed and published.
