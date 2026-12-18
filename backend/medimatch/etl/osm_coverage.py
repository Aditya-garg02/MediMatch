"""Reproducible counts for directory contact details and specialty evidence."""

from datetime import date, datetime, UTC
from pathlib import Path
from zipfile import ZipFile

from psycopg.types.json import Jsonb

from ..directory import OSM_CENTERS
from ..national_catalog import fresh
from .normalize import india_point
from .publish import connection


CITY_RADIUS_M = 25_000
METRICS = ("phone", "website", "hours", "mapped_specialty", "official_specialty")
AGG = "count(p.id) AS facilities, " + ", ".join(f"count(*) FILTER(WHERE p.{name}) AS {name}" for name in METRICS)


def top_cities(archive: Path) -> list[dict]:
    cities = []
    with ZipFile(archive) as source, source.open("cities5000.txt") as stream:
        for line in stream:
            fields = line.decode("utf-8").rstrip("\r\n").split("\t")
            if len(fields) != 19 or fields[8] != "IN" or fields[6] != "P" or not fields[14].isdigit():
                continue
            coords = india_point(fields[4], fields[5])
            if coords and fields[7] not in {"PPLX", "PPLH", "PPLQ", "PPLW"}:
                cities.append({"id": int(fields[0]), "city": fields[1], "population": int(fields[14]),
                               "lat": coords[0], "lon": coords[1]})
    cities.sort(key=lambda city: (-city["population"], city["id"]))
    if len(cities) < 50:
        raise ValueError("GeoNames source is missing the top 50 cities.")
    return cities[:50]


def with_percentages(row: dict) -> dict:
    total = row["facilities"]
    return {**row, **{f"{name}_pct": round(100 * row[name] / total, 2) if total else None for name in METRICS}}


def coverage(database: str, city_archive: Path) -> dict:
    refs = [ref for ref, center in OSM_CENTERS.items() if fresh(center, date.today()) and center["specialtyCodes"]
            and any(e["type"] in ("official_service", "specialty_network") for e in center["evidence"])]
    with connection(database) as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute("""CREATE TEMP TABLE osm_coverage ON COMMIT DROP AS
            SELECT h.id,h.location,coalesce(h.directory_state,'Unassigned') AS state,
              h.public_phone IS NOT NULL AS phone,h.public_website IS NOT NULL AS website,h.opening_hours IS NOT NULL AS hours,
              EXISTS (SELECT FROM facility_specialties s WHERE s.hospital_id=h.id AND s.source='osm' AND NOT s.inferred) AS mapped_specialty,
              EXISTS (SELECT FROM facility_sources s WHERE s.hospital_id=h.id AND s.source='osm' AND s.external_id=ANY(%s)) AS official_specialty
            FROM hospitals h WHERE h.is_published AND EXISTS(SELECT FROM facility_sources f WHERE f.hospital_id=h.id AND f.source='osm')""", (refs,))
        conn.execute("CREATE INDEX ON osm_coverage USING gist(location)")
        conn.execute("ANALYZE osm_coverage")
        total = conn.execute(f"SELECT {AGG} FROM osm_coverage p").fetchone()
        states = conn.execute(f"""WITH regions AS (
            SELECT state FROM directory_localities UNION SELECT state FROM osm_coverage)
            SELECT r.state,{AGG} FROM regions r LEFT JOIN osm_coverage p USING (state)
            GROUP BY r.state ORDER BY r.state""").fetchall()
        cities = conn.execute(f"""SELECT c.id,c.city,c.population,{AGG} FROM
            jsonb_to_recordset(%s) c(id integer,city text,population integer,lat float8,lon float8)
            LEFT JOIN osm_coverage p ON ST_DWithin(p.location,ST_SetSRID(ST_MakePoint(c.lon,c.lat),4326)::geography,%s)
            GROUP BY c.id,c.city,c.population ORDER BY c.population DESC,c.id""", (Jsonb(top_cities(city_archive)), CITY_RADIUS_M)).fetchall()
        datasets = conn.execute("SELECT kind,count(*) AS objects FROM osm_health_facilities GROUP BY kind ORDER BY kind").fetchall()
    return {"measured_at": datetime.now(UTC).isoformat(), "population_source": "GeoNames cities5000 (CC BY 4.0)",
            "city_radius_km": CITY_RADIUS_M // 1000, "national": with_percentages(total),
            "states": [with_percentages(row) for row in states], "cities": [with_percentages(row) for row in cities],
            "raw_osm_objects": datasets}


def comparison(before: dict, after: dict) -> str:
    header = ["Area", "Facilities (before → after)", "Phone %", "Website %", "Hours %", "Mapped specialty %", "Official specialty %"]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] + ["---:"] * 6) + " |"]

    def row(area, first, last):
        keys = ("facilities", *(f"{name}_pct" for name in METRICS))
        def show(entry, key):
            value = entry.get(key)
            return "—" if value is None else f"{value:,}" if key == "facilities" else f"{value:.2f}"
        return "| " + " | ".join([area.replace("|", "&#124;"), *(f"{show(first, key)} → {show(last, key)}" for key in keys)]) + " |"

    lines.append(row("India", before["national"], after["national"]))
    for group, key, name in (("states", "state", "state"), ("cities", "id", "city")):
        old, new = ({entry[key]: entry for entry in source[group]} for source in (before, after))
        for code in dict.fromkeys((*old, *new)):
            lines.append(row((new.get(code) or old[code])[name], old.get(code, {}), new.get(code, {})))
    return "\n".join(lines) + "\n"
