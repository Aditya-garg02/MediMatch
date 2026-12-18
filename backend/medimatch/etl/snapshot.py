import csv
from dataclasses import asdict, fields
from datetime import UTC, datetime
import gzip
from hashlib import sha256
from io import TextIOWrapper
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .normalize import Facility, Locality, admin_index, facility_rows, locality_rows, postal_rows
from .sources import FILES, HOT_ZIP, USER_AGENT, checksum, fetch, utc_time


class SnapshotSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["osm", "geonames_localities", "geonames_pins"]
    license: str
    url: str
    source_as_of: str | None
    source_checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    file: Literal["osm-facilities.csv.gz", "geonames-localities.csv.gz", "geonames-pins.csv.gz"]
    file_checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    stats: dict


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    collected_at: datetime
    sources: list[SnapshotSource] = Field(min_length=3, max_length=3)


def combine_digest(*digests: str) -> str:
    return sha256(":".join(digests).encode("ascii")).hexdigest()


def write_rows(path: Path, row_type, rows) -> str:
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            with TextIOWrapper(compressed, encoding="utf-8", newline="") as stream:
                csv_out = csv.DictWriter(stream, fieldnames=[item.name for item in fields(row_type)], lineterminator="\n")
                csv_out.writeheader()
                csv_out.writerows(asdict(row) for row in rows)
    return checksum(path)


def load_manifest(directory: Path) -> Snapshot:
    manifest = Snapshot.model_validate_json((directory / "manifest.json").read_bytes())
    expected = {"osm": "osm-facilities.csv.gz", "geonames_localities": "geonames-localities.csv.gz",
                "geonames_pins": "geonames-pins.csv.gz"}
    if {item.source: item.file for item in manifest.sources} != expected:
        raise ValueError("The snapshot source inventory is inconsistent.")
    for item in manifest.sources:
        if item.license != ("ODbL-1.0" if item.source == "osm" else "CC-BY-4.0"):
            raise ValueError("An input license differs from the published source manifest.")
        if utc_time(item.source_as_of) and utc_time(item.source_as_of) > datetime.now(UTC):
            raise ValueError(f"The source date for {item.source} is in the future.")
        if checksum(directory / item.file) != item.file_checksum:
            raise ValueError(f"The generated file checksum did not match: {item.file}.")
    return manifest


def collect(cache: Path, output: Path, offline: bool = False) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    if offline:
        return prepare(cache, output, True)
    # Concurrent refreshes normalize their own downloads. Shared offline files are updated only
    # after the source metadata, archive counts and normalized files have passed validation.
    with TemporaryDirectory(dir=cache) as download_dir:
        incoming = Path(download_dir)
        snapshot = prepare(incoming, output, False)
        for name in FILES:
            os.replace(incoming / name, cache / name)
        return snapshot


def prepare(cache: Path, output: Path, offline: bool) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(45, connect=12), follow_redirects=True) as client:
        resources = {name: fetch(client, name, cache, offline) for name in FILES}
    hot = json.loads(resources["hot-metadata.json"].path.read_bytes())
    properties = hot["properties"]
    if hot["id"] != "hotosm_ind_health_facilities-osm" or properties["license"] != "ODbL-1.0":
        raise ValueError("The HOT India dataset identity or license changed.")
    asset = hot["assets"]["geojson"]
    if asset["href"] != HOT_ZIP or asset.get("file:size") != resources["hot-facilities.zip"].path.stat().st_size:
        raise ValueError("The facility archive no longer matches the publisher manifest.")
    source_date = utc_time(properties["oex:snapshot"])
    if not source_date:
        raise ValueError("The publisher omitted the OSM snapshot date.")
    states = admin_index(resources["geonames-admin1.txt"].path)
    districts = admin_index(resources["geonames-admin2.txt"].path)
    if len(set(states.values())) < 36 or len(districts) < 500:
        raise ValueError("The India administrative indexes are incomplete.")
    facility, facility_stats = facility_rows(resources["hot-facilities.zip"].path, states)
    if facility_stats.get("input") != properties["table:row_count"]:
        raise ValueError("The number of facility records differs from the publisher manifest.")
    locality, locality_stats = locality_rows(resources["geonames-india.zip"].path, states, districts)
    pins, pin_stats = postal_rows(resources["geonames-pins.zip"].path, states)
    if facility_stats["accepted"] < 10_000 or locality_stats["accepted"] < 50_000 or pin_stats["unique_pins"] < 12_000:
        raise ValueError("Input coverage is unexpectedly small. No snapshot was published.")
    data = [
        ("osm", "osm-facilities.csv.gz", Facility, facility, facility_stats,
         "ODbL-1.0", resources["hot-facilities.zip"], source_date.isoformat(),
         combine_digest(resources["hot-facilities.zip"].sha256, resources["hot-metadata.json"].sha256)),
        ("geonames_localities", "geonames-localities.csv.gz", Locality, locality, locality_stats,
         "CC-BY-4.0", resources["geonames-india.zip"], resources["geonames-india.zip"].modified_at,
         combine_digest(resources["geonames-india.zip"].sha256, resources["geonames-admin1.txt"].sha256,
                        resources["geonames-admin2.txt"].sha256)),
        ("geonames_pins", "geonames-pins.csv.gz", Locality, pins, pin_stats,
         "CC-BY-4.0", resources["geonames-pins.zip"], resources["geonames-pins.zip"].modified_at,
         combine_digest(resources["geonames-pins.zip"].sha256, resources["geonames-admin1.txt"].sha256)),
    ]
    with TemporaryDirectory(dir=output) as work:
        temporary = Path(work) / "bundle"
        temporary.mkdir()
        collected = []
        for source, name, row_type, rows, stats, license_name, resource, as_of, source_digest in data:
            file_digest = write_rows(temporary / name, row_type, rows)
            collected.append(SnapshotSource(source=source, license=license_name, url=resource.url, source_as_of=as_of,
                                            source_checksum=source_digest, file=name, file_checksum=file_digest, stats=stats))
        manifest = Snapshot(version=1, collected_at=datetime.now(UTC), sources=collected)
        (temporary / "manifest.json").write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
        (temporary / "LICENSES.txt").write_text(
            "osm-facilities.csv.gz: © OpenStreetMap contributors, ODbL-1.0.\n"
            "Source: Humanitarian OpenStreetMap Team, Health Facilities of India, from Geofabrik.\n"
            "https://www.openstreetmap.org/copyright\nhttps://opendatacommons.org/licenses/odbl/1-0/\n\n"
            "geonames-localities.csv.gz and geonames-pins.csv.gz: © GeoNames, CC BY 4.0.\n"
            "https://www.geonames.org/\nhttps://creativecommons.org/licenses/by/4.0/\n\n"
            "MediMatch filtered and normalized the records, selected representative facility points,\n"
            "and deduplicated source records. Postal coordinates are approximate.\n", encoding="utf-8",
        )
        bundle = combine_digest(*(combine_digest(item.file_checksum, item.source_checksum) for item in collected))
        target = output / ("india-" + bundle[:16])
        try:
            temporary.rename(target)
        except OSError:
            if not target.is_dir():
                raise
            load_manifest(target)
        return target
