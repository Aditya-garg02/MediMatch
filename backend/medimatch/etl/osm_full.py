"""Load public healthcare tags and their original geometries from a Geofabrik PBF."""

from collections import Counter, defaultdict
from datetime import datetime
from hashlib import file_digest
import json
from math import cos, floor, hypot, radians
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid5

from psycopg.types.json import Jsonb
from shapely.errors import ShapelyError
from shapely.geometry import shape

from .normalize import GENERIC_NAMES, OSM_ID, PHONE, SPECIALTIES, india_point, label
from .publish import FACILITY_NAMESPACE, connection, import_lock


SOURCE = "https://download.geofabrik.de/asia/india.html"
ATTRIBUTION = "© OpenStreetMap contributors (ODbL 1.0)"
KINDS = ("hospital", "clinic", "doctors", "dentist", "pharmacy", "laboratory", "blood_donation")
KIND_ALIASES = {"blood_bank": "blood_donation", "medical_laboratory": "laboratory"}


def phone_number(value: str) -> str | None:
    number = label(value, 150).split(";")[0].strip()
    return number if PHONE.fullmatch(number) and 7 <= sum(ch.isdigit() for ch in number) <= 18 else None


def website_url(value: str) -> str | None:
    value = value.split(";")[0].strip()
    if not value or len(value) > 500 or any(ch.isspace() or ch in "\\<>" for ch in value):
        return None
    try:
        if "://" not in value:
            value = "https://" + value
        url = urlsplit(value)
        if url.scheme in {"http", "https"} and url.hostname and "." in url.hostname and not url.username and not url.password:
            return value
    except ValueError:
        return None
    return None


def feature_record(feature: dict) -> dict | None:
    tags = dict(feature.get("properties") or {})
    reference = f"{tags.pop('@type', '')}/{tags.pop('@id', '')}"
    if not OSM_ID.fullmatch(reference):
        return None
    healthcare = tags.get("healthcare", "").strip().casefold()
    amenity = tags.get("amenity", "").strip().casefold()
    kinds = {KIND_ALIASES.get(value, value) for value in (healthcare, amenity)}.intersection(KINDS)
    if (not kinds and healthcare in {"", "no"}) or {"clinic", "hospital"} <= kinds:
        return None
    geometry = feature.get("geometry") or {}
    try:
        point = shape(geometry).representative_point()
        coords = None if point.is_empty else india_point(point.y, point.x)
    except (ShapelyError, ValueError, IndexError, TypeError, KeyError):
        return None
    if not coords:
        return None
    names = (value for key, value in sorted(tags.items()) if key.startswith("name:"))
    name = label(tags.get("name")) or label(tags.get("name:en")) or next((label(value) for value in names if label(value)), None)
    city = next((label(tags.get(key)) for key in ("addr:city", "addr:town", "addr:village") if label(tags.get(key))), None)
    address_parts = (label(tags.get(key)) for key in ("addr:housenumber", "addr:street", "addr:suburb", "addr:place"))
    address = label(tags.get("addr:full"), 300) or ", ".join(dict.fromkeys(p for p in (*address_parts, city, label(tags.get("addr:postcode"))) if p))
    specialties = {SPECIALTIES[key] for tag in ("healthcare:speciality", "healthcare:specialty", "speciality")
                   for part in tags.get(tag, "").split(";") if (key := part.strip().casefold()) in SPECIALTIES}
    return {
        "external_id": reference, "venue_id": str(uuid5(FACILITY_NAMESPACE, reference)),
        "kind": next((kind for kind in KINDS if kind in kinds), "other_healthcare"),
        "name": name, "city": city, "address": address or None,
        "phone": phone_number(tags.get("contact:phone", "")) or phone_number(tags.get("phone", "")),
        "website": website_url(tags.get("contact:website", "")) or website_url(tags.get("website", "")),
        "opening_hours": label(tags.get("opening_hours"), 1000) or None, "raw_tags": tags, "geometry": geometry,
        "lat": coords[0], "lon": coords[1], "specialties": sorted(specialties),
    }


def extract(pbf: Path) -> tuple[datetime, dict[str, dict], dict]:
    raw_date = subprocess.check_output(["osmium", "fileinfo", "-g", "header.option.osmosis_replication_timestamp", str(pbf)],
                                       text=True).strip()
    date = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("Geofabrik snapshot needs a replication timestamp with a timezone.")
    with TemporaryDirectory(prefix="osm-health-", dir=Path.cwd()) as directory:
        selected = Path(directory) / "health.osm.pbf"
        exported = Path(directory) / "health.geojsonseq"
        values = ",".join(KINDS)
        subprocess.run(["osmium", "tags-filter", "--no-progress", "-o", str(selected), str(pbf),
                        f"nwr/amenity={values},blood_bank,medical_laboratory", "nwr/healthcare", "--remove-tags"], check=True)
        subprocess.run(["osmium", "export", "--no-progress", "-a", "type,id", "-f", "geojsonseq",
                        "-o", str(exported), str(selected)], check=True)
        records = {}
        stats = Counter()
        with exported.open("rb") as stream:
            for line in stream:
                stats["exported_geometries"] += 1
                row = feature_record(json.loads(line.lstrip(b"\x1e")))
                if row is None:
                    stats["outside_scope_or_unusable_geometry"] += 1
                    continue
                ref = row["external_id"]
                if ref not in records or row["geometry"]["type"].endswith("Polygon"):
                    records[ref] = row
    stats["accepted_source_ids"] = len(records)
    return date, records, dict(stats)


STAGE = """CREATE TEMP TABLE osm_stage ON COMMIT DROP AS
           SELECT f.*,NULL::uuid AS venue_id,ARRAY[]::text[] AS specialties FROM osm_health_facilities f WITH NO DATA"""
STAGE_INSERT = """INSERT INTO osm_stage
    SELECT external_id,kind,name,city,address,phone,website,opening_hours,raw_tags,ST_GeomFromGeoJSON(geometry),
           ST_SetSRID(ST_MakePoint(lon,lat),4326)::geography,%s,venue_id,specialties
    FROM jsonb_to_recordset(%s) AS f(external_id text,kind text,name text,city text,address text,phone text,
       website text,opening_hours text,raw_tags jsonb,geometry jsonb,lon float8,lat float8,venue_id uuid,specialties text[])"""


def publish_tags(database: str, pbf: Path) -> dict:
    pbf = pbf.resolve(strict=True)
    with pbf.open("rb") as stream:
        checksum = file_digest(stream, "sha256").hexdigest()
    date, records, stats = extract(pbf)
    categories = Counter(row["kind"] for row in records.values())
    minimum = {"hospital": 5_000, "clinic": 5_000}
    if any(categories[kind] < total for kind, total in minimum.items()) or not all(categories[kind] for kind in KINDS):
        raise ValueError("The input does not cover all facility types at national scale.")
    stats = {**stats, "by_kind": dict(sorted(categories.items())), "attribution": ATTRIBUTION}
    with connection(database) as conn, conn.transaction():
        import_lock(conn)
        last = conn.execute("""SELECT source_as_of,checksum_sha256,accepted_count FROM directory_import_runs
            WHERE source='osm' AND dataset_key='IN-full-tags' ORDER BY published_at DESC LIMIT 1""").fetchone()
        if last and last["checksum_sha256"] == checksum:
            return {"publication": "unchanged", "as_of": date.isoformat(), **stats}
        if last and (date < last["source_as_of"] or len(records) < last["accepted_count"] * .8):
            raise ValueError("The OSM file is older or has lost over 20% of the previous coverage.")
        conn.execute(STAGE)
        rows = list(records.values())
        for index in range(0, len(rows), 1000):
            conn.execute(STAGE_INSERT, (date, Jsonb(rows[index:index + 1000])))
        conn.execute("CREATE UNIQUE INDEX ON osm_stage (external_id)")
        conn.execute("TRUNCATE osm_health_facilities")
        conn.execute("""INSERT INTO osm_health_facilities SELECT external_id,kind,name,city,address,phone,website,
            opening_hours,raw_tags,geometry,location,observed_at FROM osm_stage""")
        stats["published_named_venues"] = update_venues(conn, date)
        conn.execute("""INSERT INTO directory_import_runs(source,dataset_key,source_url,license_name,
            source_as_of,checksum_sha256,accepted_count,stats) VALUES ('osm','IN-full-tags',%s,'ODbL 1.0',%s,%s,%s,%s)""",
                     (SOURCE, date, checksum, len(records), Jsonb(stats)))
    from .specialty_inference import refresh

    refresh(database)
    return {"publication": "published", "as_of": date.isoformat(), **stats}


def update_venues(conn, date: datetime) -> int:
    conn.execute("""UPDATE osm_stage s SET venue_id=f.hospital_id FROM facility_sources f
                 WHERE f.source='osm' AND f.external_id=s.external_id""")
    conn.execute("""DELETE FROM osm_stage WHERE kind NOT IN ('hospital','clinic') OR name IS NULL""")
    aliases = resolve_aliases(conn.execute("""SELECT s.external_id,s.venue_id,s.name,s.kind,
        ST_Y(s.location::geometry) AS lat,ST_X(s.location::geometry) AS lon,(h.id IS NOT NULL) AS known
        FROM osm_stage s LEFT JOIN hospitals h ON h.id=s.venue_id ORDER BY known DESC,s.external_id"""))
    with conn.cursor() as cursor:
        cursor.executemany("UPDATE osm_stage SET venue_id=%s WHERE external_id=%s", aliases)
    conn.execute("CREATE INDEX ON osm_stage (venue_id)")
    count = conn.execute("""INSERT INTO hospitals (id,kind,display_name,address,location,timezone,source_url,checked_at,is_published)
        SELECT DISTINCT ON (venue_id) venue_id,kind,name,address,location,'Asia/Kolkata',
               'https://www.openstreetmap.org/'||external_id,%s,true FROM osm_stage
        ORDER BY venue_id,(address IS NOT NULL) DESC,external_id
        ON CONFLICT (id) DO UPDATE SET checked_at=excluded.checked_at,is_published=true
        WHERE NOT EXISTS (SELECT FROM facility_sources p WHERE p.hospital_id=hospitals.id AND p.source='clinic_partner')""", (date,)).rowcount
    conn.execute("""INSERT INTO facility_sources (hospital_id,source,external_id,source_url,last_seen_at)
        SELECT venue_id,'osm',external_id,'https://www.openstreetmap.org/'||external_id,%s FROM osm_stage
        ON CONFLICT(source,external_id) DO UPDATE SET last_seen_at=excluded.last_seen_at""", (date,))
    conn.execute("""WITH unresolved AS MATERIALIZED (
        SELECT h.id,h.location FROM hospitals h JOIN (SELECT DISTINCT venue_id FROM osm_stage) s ON s.venue_id=h.id
        WHERE h.directory_state IS NULL AND h.is_published
    ), nearest AS (
        SELECT h.id,l.state,l.district FROM unresolved h JOIN LATERAL (
          SELECT state,district,location FROM directory_localities l WHERE l.code LIKE 'gn:%'
          ORDER BY l.location <-> h.location LIMIT 1
        ) l ON ST_DWithin(h.location,l.location,15000)
    ) UPDATE hospitals h SET directory_state=nearest.state,directory_district=nearest.district FROM nearest WHERE h.id=nearest.id""")
    conn.execute("""WITH candidates AS (
        SELECT s.venue_id,field,value,jsonb_build_object('source','osm','url','https://www.openstreetmap.org/'||s.external_id,
               'checkedOn',to_char(s.observed_at AT TIME ZONE 'UTC','YYYY-MM-DD')) AS origin,s.external_id
        FROM osm_stage s CROSS JOIN LATERAL (VALUES ('phone',s.phone),('website',s.website),
          ('hours',s.opening_hours),('address',s.address)) v(field,value)
        WHERE value IS NOT NULL),
        preferred AS (SELECT DISTINCT ON (venue_id,field) * FROM candidates ORDER BY venue_id,field,external_id),
        picked AS (SELECT venue_id,jsonb_object_agg(field,value) AS fields,jsonb_object_agg(field,origin) AS evidence
                   FROM preferred GROUP BY venue_id)
        UPDATE hospitals h SET public_phone=p.fields->>'phone',public_website=p.fields->>'website',
          address=coalesce(p.fields->>'address',h.address),
          opening_hours=CASE WHEN p.fields ? 'hours' THEN jsonb_build_object('summary',p.fields->>'hours') END,
          osm_field_sources=coalesce(p.evidence,'{}')
        FROM (SELECT DISTINCT venue_id FROM osm_stage) s LEFT JOIN picked p USING(venue_id)
        WHERE h.id=s.venue_id AND NOT EXISTS (SELECT FROM facility_sources f WHERE f.hospital_id=h.id AND f.source='clinic_partner')""")
    conn.execute("""DELETE FROM facility_specialties f WHERE f.source='osm' AND NOT f.inferred
                 AND EXISTS (SELECT FROM osm_stage s WHERE s.venue_id=f.hospital_id)""")
    conn.execute("""INSERT INTO facility_specialties(hospital_id,specialty_code,source,inferred,evidence,checked_at)
        SELECT DISTINCT ON (x.venue_id,s.code) x.venue_id,s.code,'osm',false,
           jsonb_build_object('origin',jsonb_build_object('source','osm','url','https://www.openstreetmap.org/'||x.external_id,
               'checkedOn',to_char(x.observed_at AT TIME ZONE 'UTC','YYYY-MM-DD'))),x.observed_at
        FROM osm_stage x CROSS JOIN LATERAL unnest(x.specialties) c(code) JOIN specialties s ON s.code=c.code
        ORDER BY x.venue_id,s.code,x.external_id ON CONFLICT(hospital_id,specialty_code,source)
        DO UPDATE SET inferred=false,evidence=excluded.evidence,checked_at=excluded.checked_at,confidence=NULL""")
    return count


def resolve_aliases(rows) -> list[tuple]:
    """Keep existing venue IDs and compare exact names within cells wider than 25 m in India."""
    cells = defaultdict(list)
    aliases = []
    for row in rows:
        name = row["name"].casefold()
        if name in GENERIC_NAMES:
            continue
        lat, lon = row["lat"], row["lon"]
        x, y = floor(lat * 3000), floor(lon * 3000)
        key = (row["kind"], name)
        if not row["known"]:
            matches = [other for dx in (-1, 0, 1) for dy in (-1, 0, 1) for other in cells.get((*key, x + dx, y + dy), ())
                       if hypot(lat - other["lat"], (lon - other["lon"]) * cos(radians(lat))) * 111_200 <= 25]
            if matches:
                canonical = min(matches, key=lambda other: (not other["known"], other["external_id"]))
                aliases.append((canonical["venue_id"], row["external_id"]))
                continue
        cells[(*key, x, y)].append(row)
    return aliases
