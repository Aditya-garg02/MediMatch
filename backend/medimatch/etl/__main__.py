import argparse
import csv
import json
import os
from pathlib import Path
import sys
from zipfile import BadZipFile

import httpx
import ijson
import psycopg
from pydantic import ValidationError

from ..core import Problem
from ..national_catalog import catalog_quality
from .clinical_sources import icd_import, mimic_dictionary
from .normalize import india_point
from .partners import PartnerFeed, partner_import, stale_checks
from .publish import publish
from .snapshot import collect, load_manifest
from .sources import USER_AGENT


DEFAULT_OUTPUT = Path(".medimatch-data")
OVERPASS = "https://overpass-api.de/api/interpreter"


def required_env(name: str) -> str:
    if not (value := os.getenv(name)):
        raise ValueError(f"Set {name} before running this command.")
    return value


def options(cmd):
    cmd.add_argument("--cache", type=Path, default=DEFAULT_OUTPUT / "cache")
    cmd.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    cmd.add_argument("--offline", action="store_true", help="Use previously downloaded source files.")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="MediMatch licensed data imports")
    sub = root.add_subparsers(dest="command", required=True)
    options(sub.add_parser("collect", help="Fetch and normalize the open India directory snapshots."))
    options(sub.add_parser("refresh", help="Collect and atomically publish the open snapshots."))
    bootstrap = sub.add_parser("bootstrap", help="Publish the most recently collected bundle, or fetch one on first use.")
    options(bootstrap)
    bootstrap.add_argument("--seeds", type=Path, help="An optional directory of ready-to-publish bundles.")
    load = sub.add_parser("publish", help="Load a previously collected snapshot into PostGIS.")
    load.add_argument("snapshot", type=Path)
    feed = sub.add_parser("partner", help="Import an authorized provider feed as draft clinician profiles.")
    feed.add_argument("feed", type=Path)
    sub.add_parser("specialist-audit", help="Validate the official catalog and list missing, duplicate and stale entries.")
    inference = sub.add_parser("infer-specialties", help="Infer sourced specialty search leads from facility names.")
    inference.add_argument("--snapshot", type=Path)
    full_osm = sub.add_parser("osm-full", help="Extract and publish full healthcare tags from the India Geofabrik PBF.")
    full_osm.add_argument("snapshot", type=Path)
    report = sub.add_parser("osm-coverage", help="Measure published directory contact and specialty coverage.")
    report.add_argument("cities", type=Path, help="GeoNames cities5000.zip downloaded from GeoNames.")
    compare = sub.add_parser("osm-compare", help="Compare two coverage reports as a Markdown table.")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    health = sub.add_parser("health-topics", help="Download MedlinePlus reference topics for clinical review.")
    health.add_argument("--output", type=Path, default=DEFAULT_OUTPUT / "clinical" / "health-topics.json")
    sub.add_parser("partner-schema", help="Print the JSON Schema accepted by the authorized feed importer.")
    verify = sub.add_parser("verification-due", help="Count upcoming clinician registration and affiliation reviews.")
    verify.add_argument("--within-days", type=int, default=30, choices=range(0, 91), metavar="0–90")
    dictionary = sub.add_parser("mimic-lab-dictionary", help="Fetch open MIMIC demo terminology for parser tests.")
    options(dictionary)
    icd = sub.add_parser("icd11", help="Import a selected WHO release and MMS code list as draft terminology.")
    icd.add_argument("--release", required=True)
    icd.add_argument("codes", nargs="+")
    spot = sub.add_parser("overpass-check", help="Check open facility counts in a small public area.")
    spot.add_argument("--lat", required=True, type=float)
    spot.add_argument("--lon", required=True, type=float)
    spot.add_argument("--radius-m", type=int, default=1500)
    return root


def overpass_check(lat: float, lon: float, radius: int) -> dict:
    coords = india_point(lat, lon)
    if not coords or not 100 <= radius <= 5_000:
        raise ValueError("Choose a public India location and a radius of 100–5,000 m.")
    # Operator spot check only. This query is never called by user-facing search.
    circle = f"around:{radius},{coords[0]},{coords[1]}"
    query = ('[out:json][timeout:20];('
             f'nwr({circle})["amenity"~"^(hospital|clinic)$"];'
             f'nwr({circle})["healthcare"~"^(hospital|clinic)$"];'
             ');out count;')
    response = httpx.post(OVERPASS, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=28)
    response.raise_for_status()
    result = response.json()
    counts = next((item["tags"] for item in result["elements"] if item["type"] == "count"), None)
    if result.get("remark") or counts is None:
        raise ValueError("The public Overpass endpoint did not return a complete count.")
    return {"radius_m": radius, "counts": {name: int(counts[name]) for name in ("nodes", "ways", "relations", "total")}}


def execute(args) -> dict:
    command = args.command
    if command in ("collect", "refresh", "bootstrap"):
        database = required_env("MM_DATABASE_URL") if command != "collect" else None
        directory = None
        if command == "bootstrap":
            roots = (args.output, args.seeds) if args.seeds else (args.output,)
            candidates = (path for root in roots for path in root.glob("india-*") if (path / "manifest.json").is_file())
            directory = max(candidates, key=lambda path: ((path / "manifest.json").stat().st_mtime_ns, path.name), default=None)
        if directory is None:
            directory = collect(args.cache, args.output, args.offline)
        manifest = load_manifest(directory)
        summary = {"snapshot": str(directory.resolve()),
                   "sources": {item.source: item.stats["accepted"] for item in manifest.sources}}
        if database:
            summary["database"] = publish(database, directory)
        return summary
    if command == "mimic-lab-dictionary":
        return mimic_dictionary(args.cache, args.output / "clinical", args.offline)
    if command == "health-topics":
        from .health_topics import collect as collect_topics
        return collect_topics(args.output)
    if command == "specialist-audit":
        return catalog_quality()
    if command == "partner-schema":
        return PartnerFeed.model_json_schema()
    if command == "overpass-check":
        return overpass_check(args.lat, args.lon, args.radius_m)
    database = required_env("MM_DATABASE_URL")
    if command == "osm-full":
        from .osm_full import publish_tags
        return publish_tags(database, args.snapshot)
    if command == "osm-coverage":
        from .osm_coverage import coverage
        return coverage(database, args.cities)
    if command == "infer-specialties":
        from .specialty_inference import refresh
        return refresh(database, args.snapshot)
    if command == "publish":
        return publish(database, args.snapshot)
    if command == "partner":
        return partner_import(database, args.feed)
    if command == "verification-due":
        return stale_checks(database, args.within_days)
    return icd_import(database, args.release, args.codes, required_env("MM_WHO_ICD_CLIENT_ID"),
                      required_env("MM_WHO_ICD_CLIENT_SECRET"))


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "osm-compare":
            from .osm_coverage import comparison
            print(comparison(json.loads(args.before.read_text(encoding="utf-8-sig")),
                             json.loads(args.after.read_text(encoding="utf-8-sig"))), end="")
            return 0
        print(json.dumps(execute(args), ensure_ascii=True, indent=2))
        return 0
    except ValidationError:
        message = "Input failed schema validation. Check the feed or snapshot format."
    except httpx.HTTPStatusError as exc:
        message = f"Source request failed with HTTP {exc.response.status_code}."
    except httpx.HTTPError as exc:
        message = f"Source request failed ({type(exc).__name__})."
    except psycopg.Error as exc:
        message = f"Database publication failed ({type(exc).__name__}). Review migrations and data conflicts."
    except Problem as exc:
        message = exc.detail
    except (ValueError, OSError, KeyError, csv.Error, BadZipFile, ijson.JSONError) as exc:
        message = str(exc)
    print(f"ETL stopped: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
