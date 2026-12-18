import csv
import gzip
from pathlib import Path
from uuid import UUID, uuid5

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .normalize import OSM_ID, PHONE, PIN, SPECIALTIES, india_point, label
from .snapshot import SnapshotSource, combine_digest, load_manifest
from .sources import utc_time


FACILITY_NAMESPACE = UUID("88cd204d-8f20-4f10-a94f-3f86dd5a39ba")
BATCH_SIZE = 2_000
MINIMUM = {"osm": 10_000, "geonames_localities": 50_000, "geonames_pins": 12_000}


def connection(database: str):
    return psycopg.connect(database, autocommit=True, row_factory=dict_row, prepare_threshold=None,
                           application_name="medimatch-directory-etl")


def import_lock(conn) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(6315843947)")


def guard(conn, item: SnapshotSource) -> bool:
    last = conn.execute(
        """SELECT source_as_of,checksum_sha256,accepted_count,stats FROM directory_import_runs
           WHERE source=%s AND dataset_key='IN' ORDER BY published_at DESC,id DESC LIMIT 1""", (item.source,),
    ).fetchone()
    count = int(item.stats["accepted"])
    if count < MINIMUM[item.source]:
        raise ValueError(f"The {item.source} snapshot is below the minimum national coverage.")
    if not last:
        return True
    if last["checksum_sha256"] == combine_digest(item.source_checksum, item.file_checksum):
        return False
    as_of = utc_time(item.source_as_of)
    if last["source_as_of"] and (not as_of or as_of < last["source_as_of"]):
        raise ValueError(f"The {item.source} snapshot is older than the published version.")
    if count < last["accepted_count"] * .80:
        raise ValueError(f"The {item.source} snapshot lost over 20% of its accepted records.")
    states = item.stats.get("by_state", {})
    for state, previous in last["stats"].get("by_state", {}).items():
        if state != "Unassigned" and previous >= 100 and states.get(state, 0) < previous * .65:
            raise ValueError(f"The {item.source} snapshot unexpectedly lost coverage in {state}.")
    return True


def ledger(conn, item: SnapshotSource):
    conn.execute(
        """INSERT INTO directory_import_runs
           (source,dataset_key,source_url,license_name,source_as_of,checksum_sha256,accepted_count,stats)
           VALUES (%s,'IN',%s,%s,%s,%s,%s,%s)""",
        (item.source, item.url, item.license, utc_time(item.source_as_of),
         combine_digest(item.source_checksum, item.file_checksum),
         int(item.stats["accepted"]), Jsonb({**item.stats, "source_checksum_sha256": item.source_checksum,
                                            "normalized_checksum_sha256": item.file_checksum})),
    )


def staged_csv(path: Path, parse, conn, statement: str) -> int:
    count, batch = 0, []
    with gzip.open(path, "rt", encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            batch.append(parse(row))
            if len(batch) >= BATCH_SIZE:
                conn.execute(statement, (Jsonb(batch),))
                count += len(batch)
                batch.clear()
    if batch:
        conn.execute(statement, (Jsonb(batch),))
        count += len(batch)
    return count


def facility_record(row: dict) -> dict:
    ref, canonical = row["external_id"], row["canonical_id"]
    codes = row["specialties"].split("|") if row["specialties"] else []
    coords = india_point(row["lat"], row["lon"])
    phone = label(row.get("phone"), 30)
    if not (OSM_ID.fullmatch(ref) and OSM_ID.fullmatch(canonical) and row["kind"] in {"hospital", "clinic"}
            and coords and label(row["name"]) == row["name"] and row["name"]
            and set(codes) <= set(SPECIALTIES.values())
            and (not phone or PHONE.fullmatch(phone))):
        raise ValueError("The snapshot contains an invalid facility record.")
    return {"source_id": ref, "canonical_id": canonical, "venue_id": str(uuid5(FACILITY_NAMESPACE, canonical)),
            "kind": row["kind"], "name": row["name"], "address": label(row["address"], 330) or None,
            "lat": coords[0], "lon": coords[1], "specialties": codes, "phone": phone or None}


def publish_facilities(conn, path: Path, item: SnapshotSource):
    conn.execute(
        """CREATE TEMP TABLE stage_facility (source_id text PRIMARY KEY, canonical_id text NOT NULL,
           venue_id uuid NOT NULL, kind text NOT NULL, name text NOT NULL, address text, lat double precision NOT NULL,
           lon double precision NOT NULL, specialties text[] NOT NULL, phone text) ON COMMIT DROP""",
    )
    seen = staged_csv(path, facility_record, conn,
                      """INSERT INTO stage_facility SELECT * FROM jsonb_to_recordset(%s)
                         AS x(source_id text,canonical_id text,venue_id uuid,kind text,name text,address text,
                              lat double precision,lon double precision,specialties text[],phone text)""")
    if seen != item.stats["accepted_source_ids"]:
        raise ValueError("Facility source-ID count changed during staging.")
    conn.execute("CREATE INDEX ON stage_facility (venue_id)")
    counts = conn.execute(
        """SELECT count(*) FILTER (WHERE f.source_id=f.canonical_id) AS canonical,
                  count(*) FILTER (WHERE p.source_id IS NULL OR p.canonical_id<>p.source_id) AS orphaned
           FROM stage_facility f LEFT JOIN stage_facility p ON p.source_id=f.canonical_id""",
    ).fetchone()
    if counts["canonical"] != item.stats["accepted"] or counts["orphaned"]:
        raise ValueError("Facility canonical counts or source references are inconsistent.")
    as_of = utc_time(item.source_as_of)
    if not as_of:
        raise ValueError("OSM publication requires a source date.")
    conn.execute(
        """CREATE TEMP TABLE prior_osm_venues ON COMMIT DROP AS
           SELECT DISTINCT hospital_id FROM facility_sources WHERE source='osm'""",
    )
    conn.execute(
        """INSERT INTO hospitals (id,kind,display_name,address,public_phone,location,timezone,source_url,checked_at,is_published)
           SELECT venue_id,kind,name,address,phone,ST_SetSRID(ST_MakePoint(lon,lat),4326)::geography,
                  'Asia/Kolkata','https://www.openstreetmap.org/'||source_id,%s,true
           FROM stage_facility WHERE source_id=canonical_id
           ON CONFLICT (id) DO UPDATE SET kind=excluded.kind,display_name=excluded.display_name,
               address=excluded.address,public_phone=excluded.public_phone,location=excluded.location,source_url=excluded.source_url,
               checked_at=excluded.checked_at,is_published=true
           WHERE NOT EXISTS (SELECT 1 FROM facility_sources p WHERE p.source='clinic_partner'
               AND p.hospital_id=hospitals.id)""", (as_of,),
    )
    conn.execute(
        """INSERT INTO facility_sources (hospital_id,source,external_id,source_url,last_seen_at)
           SELECT venue_id,'osm',source_id,'https://www.openstreetmap.org/'||source_id,%s FROM stage_facility
           ON CONFLICT (source,external_id) DO UPDATE SET hospital_id=excluded.hospital_id,
               source_url=excluded.source_url,last_seen_at=excluded.last_seen_at""", (as_of,),
    )
    conn.execute("""DELETE FROM facility_sources f WHERE source='osm'
                    AND NOT EXISTS (SELECT 1 FROM stage_facility s WHERE s.source_id=f.external_id)""")
    conn.execute("DELETE FROM facility_specialties WHERE source='osm'")
    conn.execute(
        """INSERT INTO facility_specialties (hospital_id,specialty_code,source)
           SELECT DISTINCT f.venue_id,s.code,'osm' FROM stage_facility f
           CROSS JOIN LATERAL unnest(f.specialties) AS code(value)
           JOIN specialties s ON s.code=code.value""",
    )
    conn.execute(
        """UPDATE hospitals h SET is_published=false FROM prior_osm_venues p
           WHERE h.id=p.hospital_id AND h.is_published AND NOT EXISTS
               (SELECT 1 FROM facility_sources f WHERE f.hospital_id=h.id AND f.source IN ('osm','clinic_partner'))""",
    )


def place_record(row: dict, postal: bool):
    pin = (row["pin"] or None) if postal else None
    code, name, state = row["code"], label(row["name"]), label(row["state"])
    coords = india_point(row["lat"], row["lon"])
    if not (name and state and len(code) <= 58 and coords):
        raise ValueError("A locality row is invalid.")
    if postal:
        if not (pin and PIN.fullmatch(pin) and code.startswith(f"pin:{pin}:")):
            raise ValueError("A postal row is invalid.")
    elif not code.startswith("gn:") or not code[3:].isascii() or not code[3:].isdigit():
        raise ValueError("A place record source ID is invalid.")
    return {"code": code, "name": name, "district": label(row["district"]) or None, "state": state, "pin": pin,
            "lat": coords[0], "lon": coords[1]}


def publish_places(conn, path: Path, item: SnapshotSource):
    conn.execute("""CREATE TEMP TABLE stage_places
        (code text PRIMARY KEY,name text NOT NULL,district text,state text NOT NULL,pin text,
         lat double precision NOT NULL,lon double precision NOT NULL) ON COMMIT DROP""")
    postal = item.source == "geonames_pins"
    seen = staged_csv(path, lambda row: place_record(row, postal), conn,
                      """INSERT INTO stage_places SELECT * FROM jsonb_to_recordset(%s)
                         AS x(code text,name text,district text,state text,pin text,lat double precision,lon double precision)""")
    if seen != item.stats["accepted"]:
        raise ValueError("Locality count changed during staging.")
    conn.execute(
        """INSERT INTO directory_localities (code,name,district,state,pin_code,location)
           SELECT code,name,district,state,pin,ST_SetSRID(ST_MakePoint(lon,lat),4326)::geography FROM stage_places
           ON CONFLICT (code) DO UPDATE SET name=excluded.name,district=excluded.district,state=excluded.state,
               pin_code=excluded.pin_code,location=excluded.location""",
    )
    conn.execute(
        """DELETE FROM directory_localities l WHERE l.code LIKE %s
           AND NOT EXISTS (SELECT 1 FROM stage_places s WHERE s.code=l.code)""", ("pin:%" if postal else "gn:%",),
    )
    conn.execute("DROP TABLE stage_places")


def publish(database: str, directory: Path) -> dict[str, str]:
    snapshot = load_manifest(directory)
    status = {}
    with connection(database) as conn, conn.transaction():
        import_lock(conn)
        for source in snapshot.sources:
            if source.source == "osm" and conn.execute(
                "SELECT 1 FROM directory_import_runs WHERE source='osm' AND dataset_key='IN-full-tags' LIMIT 1"
            ).fetchone():
                status[source.source] = "superseded-by-full-tags"
                continue
            if not guard(conn, source):
                status[source.source] = "unchanged"
                continue
            file = directory / source.file
            if source.source == "osm":
                publish_facilities(conn, file, source)
            else:
                publish_places(conn, file, source)
            ledger(conn, source)
            status[source.source] = "published"
    from .specialty_inference import refresh
    refresh(database, directory)
    return status
