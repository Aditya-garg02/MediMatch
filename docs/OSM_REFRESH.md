# India OpenStreetMap facility refresh

The full-tag import uses Geofabrik's India PBF. It preserves each eligible OSM object's original geometry and tags, including regional names, addresses, operator, emergency, bed count and wheelchair values. Public hospital and clinic listings use OSM object IDs and nearby exact-name matching to avoid introducing obvious duplicates. A matching clinic-partner venue keeps its published contact fields. Other healthcare categories are available in the raw `osm_health_facilities` table. [Geofabrik India](https://download.geofabrik.de/asia/india.html) · [Data licenses](../LICENSES.md)

Each reported phone, website, address or opening-hours value has an OSM object link and source snapshot date. Hours are displayed as written by contributors. Only the literal `24/7` value is used for the Open now filter. Map observations can be missing or stale. Users should check with the facility before travelling. Government and credentialed-doctor sources require their own collection and verification phases.

## Re-run locally

Download the India PBF and its matching checksum from Geofabrik and `cities5000.zip` from GeoNames. Set `$pbf` and `$cities` to those downloaded files. Run the following after applying migrations. Use the same city archive for both measurements. [GeoNames city dataset](https://download.geonames.org/export/dump/)

```powershell
docker compose --profile data build etl api
docker compose run --rm --no-deps migrate
docker compose --profile data run -T --rm --no-deps -v "${cities}:/tmp/cities5000.zip:ro" etl `
  python -m medimatch.etl osm-coverage /tmp/cities5000.zip | Set-Content -Encoding utf8 docs/osm-coverage-before.json
docker compose --profile data run -T --rm --no-deps -v "${pbf}:/tmp/india.osm.pbf:ro" etl `
  python -m medimatch.etl osm-full /tmp/india.osm.pbf
docker compose --profile data run -T --rm --no-deps -v "${cities}:/tmp/cities5000.zip:ro" etl `
  python -m medimatch.etl osm-coverage /tmp/cities5000.zip | Set-Content -Encoding utf8 docs/osm-coverage-after.json
$proof = (Resolve-Path docs).Path
docker compose --profile data run -T --rm --no-deps -v "${proof}:/proof:ro" etl `
  python -m medimatch.etl osm-compare /proof/osm-coverage-before.json /proof/osm-coverage-after.json
```

The national and state counts use published OSM-linked hospital and clinic listings as their denominator. Published state information takes precedence. New listings without a state can inherit a nearby GeoNames locality's state within 15 km, so border areas are approximate. City counts are the 25 km circles around the 50 largest Indian populated places by GeoNames population. Overlapping circles can count a listing twice across rows. Explicit OSM specialty coverage and official-catalog specialty coverage are shown separately. Name-only matches are excluded from both.

If a download is incomplete, verify the publisher checksum and run the import again. A partial or sharply shrinking source is rejected before replacing raw tables. Incomplete or stale contact information remains a source-data gap. Use an official facility source and record the supporting URL and review date when supplementing it.
