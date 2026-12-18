from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from zipfile import ZipFile

import httpx


HOT_BASE = "https://production-raw-data-api.s3.amazonaws.com/ISO3/IND/health_facilities/"
HOT_ITEM = HOT_BASE + "hotosm_ind_health_facilities_osm_item.json"
HOT_ZIP = HOT_BASE + "hotosm_ind_health_facilities_osm_geojson.zip"
GEONAMES = "https://download.geonames.org/export/"
FILES = {
    "hot-metadata.json": (HOT_ITEM, 100_000),
    "hot-facilities.zip": (HOT_ZIP, 120_000_000),
    "geonames-india.zip": (GEONAMES + "dump/IN.zip", 100_000_000),
    "geonames-pins.zip": (GEONAMES + "zip/IN.zip", 25_000_000),
    "geonames-admin1.txt": (GEONAMES + "dump/admin1CodesASCII.txt", 2_000_000),
    "geonames-admin2.txt": (GEONAMES + "dump/admin2Codes.txt", 15_000_000),
}
USER_AGENT = "MediMatch-Directory/0.1 (India care directory; periodic open-data import)"


@dataclass(frozen=True)
class Resource:
    path: Path
    url: str
    modified_at: str | None
    sha256: str


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        digest = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(client: httpx.Client, name: str, cache: Path, offline: bool = False) -> Resource:
    url, limit = FILES[name]
    return download(client, name, url, limit, cache, offline)


def download(client: httpx.Client, name: str, url: str, limit: int, cache: Path, offline: bool = False) -> Resource:
    dest = cache / name
    if offline:
        if not dest.is_file() or not 0 < dest.stat().st_size <= limit:
            raise ValueError(f"Missing or invalid cached source {name}.")
        return Resource(dest, url, None, checksum(dest))

    for attempt in range(3):
        temp = None
        try:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                declared = int(response.headers.get("content-length", "0"))
                if declared > limit:
                    raise ValueError(f"Source {name} exceeded its byte limit.")
                header = response.headers.get("last-modified")
                modified = parsedate_to_datetime(header).astimezone(UTC).isoformat() if header else None
                with NamedTemporaryFile(dir=cache, delete=False) as stream:
                    temp = Path(stream.name)
                    digest = sha256()
                    total = 0
                    for chunk in response.iter_bytes(chunk_size=128 * 1024):
                        total += len(chunk)
                        if total > limit:
                            raise ValueError(f"Source {name} exceeded its byte limit.")
                        digest.update(chunk)
                        stream.write(chunk)
                if not total or (declared and response.headers.get("content-encoding") in (None, "identity") and total != declared):
                    raise ValueError(f"Source {name} was incomplete.")
                os.replace(temp, dest)
                return Resource(dest, url, modified, digest.hexdigest())
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            retryable = not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in (429, 500, 502, 503, 504)
            if not retryable or attempt == 2:
                raise
            delay = 2 ** attempt
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                retry_after = exc.response.headers.get("Retry-After", "")
                if not retry_after.isdigit() or int(retry_after) > 15:
                    raise
                delay = max(delay, int(retry_after))
            time.sleep(delay)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    raise RuntimeError("Download retry ended unexpectedly.")


@contextmanager
def member(path: Path, suffix: str, max_bytes: int):
    # Read the selected file as a stream. Nothing is extracted to disk.
    with ZipFile(path) as archive:
        matches = [item for item in archive.infolist() if Path(item.filename).name == suffix]
        if len(matches) != 1 or not 0 < matches[0].file_size <= max_bytes:
            raise ValueError(f"Unexpected archive layout for {path.name}.")
        with archive.open(matches[0]) as stream:
            yield stream


def utc_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
