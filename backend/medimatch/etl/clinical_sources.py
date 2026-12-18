import csv
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import httpx
from psycopg.types.json import Jsonb

from .publish import connection, import_lock
from .sources import USER_AGENT, download


MIMIC_LABS = "https://physionet.org/files/mimic-iv-demo/2.2/hosp/d_labitems.csv.gz"
WHO_TOKEN = "https://icdaccessmanagement.who.int/connect/token"
WHO_BASE = "https://id.who.int"
WHO_RELEASE = re.compile(r"20\d{2}-(?:0[1-9]|1[0-2])")
WHO_CODE = re.compile(r"[0-9A-Z]{4}(?:\.[0-9A-Z]{1,3})?")


def mimic_dictionary(cache: Path, output: Path, offline: bool = False) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        resource = download(client, "mimic-v2.2-d-labitems.csv.gz", MIMIC_LABS, 200_000, cache, offline)
    output.mkdir(parents=True, exist_ok=True)
    temp = None
    count = 0
    try:
        with gzip.open(resource.path, "rt", encoding="utf-8", newline="") as source:
            rows = csv.DictReader(source)
            if rows.fieldnames != ["itemid", "label", "fluid", "category"]:
                raise ValueError("The MIMIC lab dictionary changed its columns.")
            with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=output, delete=False) as handle:
                temp = Path(handle.name)
                writer = csv.DictWriter(handle, fieldnames=rows.fieldnames, lineterminator="\n")
                writer.writeheader()
                seen = set()
                for row in rows:
                    identifier = row["itemid"]
                    if not identifier.isascii() or not identifier.isdigit() or identifier in seen:
                        raise ValueError("The MIMIC lab dictionary contains an invalid or duplicated item ID.")
                    seen.add(identifier)
                    if row["label"].strip():
                        writer.writerow(row)
                        count += 1
                    if count > 10_000:
                        raise ValueError("The MIMIC lab dictionary exceeds the expected record count.")
        if count < 500:
            raise ValueError("The MIMIC lab dictionary was incomplete.")
        os.replace(temp, output / "mimic-iv-demo-v2.2-lab-dictionary.csv")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    metadata = {
        "title": "MIMIC-IV Clinical Database Demo v2.2 · Laboratory dictionary",
        "authors": "Johnson, Bulgarelli, Pollard, Horng, Celi and Mark",
        "doi": "10.13026/dp1f-ex47",
        "source_url": resource.url,
        "license": "ODbL-1.0",
        "source_sha256": resource.sha256,
        "accepted": count,
        "use": "Terminology and OCR parser fixtures. Blank labels were skipped. This artifact contains no encounter rows.",
    }
    (output / "mimic-iv-demo-v2.2-lab-dictionary.source.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
    )
    return metadata


def who_rows(client: httpx.Client, release: str, codes: list[str], client_id: str, secret: str):
    endpoint = f"{WHO_BASE}/icd/release/11/{release}/mms"
    token_response = client.post(WHO_TOKEN, auth=(client_id, secret),
                                 data={"grant_type": "client_credentials", "scope": "icdapi_access"})
    token_response.raise_for_status()
    headers = {"Authorization": "Bearer " + token_response.json()["access_token"],
               "API-Version": "v2", "Accept-Language": "en", "Accept": "application/json"}
    reference = re.compile(re.escape(endpoint) + r"/\d{1,15}(?:/(?:unspecified|other))?")
    records = []
    for code in codes:
        reference_response = client.get(f"{endpoint}/codeinfo/{code}", headers=headers)
        reference_response.raise_for_status()
        result = reference_response.json()
        uri = result["stemId"]
        uri_https = uri.replace("http://id.who.int/", "https://id.who.int/", 1)
        if result["stemCode"] != code or not reference.fullmatch(uri_https):
            raise ValueError("WHO returned an unexpected ICD-11 stem code or entity URI.")
        entity_response = client.get(uri_https, headers=headers)
        entity_response.raise_for_status()
        entity = entity_response.json()
        title = entity["title"]["@value"]
        if entity.get("code") != code or entity["@id"] not in (uri, uri_https) or not isinstance(title, str) or not title.strip():
            raise ValueError("WHO returned inconsistent code, title or URI metadata.")
        records.append({"code": code, "title": title, "uri": entity["@id"]})
    return records


def icd_import(database: str, release: str, codes: list[str], client_id: str, secret: str) -> dict:
    selected = sorted({code.strip().upper() for code in codes})
    if not WHO_RELEASE.fullmatch(release) or not 1 <= len(selected) <= 100 or any(not WHO_CODE.fullmatch(code) for code in selected):
        raise ValueError("Supply a WHO release in YYYY-MM form and up to 100 individual MMS stem codes.")
    with httpx.Client(timeout=httpx.Timeout(20, connect=8), follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        records = who_rows(client, release, selected, client_id, secret)
    digest = sha256(json.dumps(records, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with connection(database) as conn, conn.transaction():
        import_lock(conn)
        previous = conn.execute(
            """SELECT EXISTS(SELECT 1 FROM directory_import_runs WHERE source='icd11'
               AND dataset_key=%s AND checksum_sha256=%s) AS imported""", (release, digest),
        ).fetchone()
        if previous["imported"]:
            return {"status": "unchanged", "submitted": len(records)}
        count = 0
        for item in records:
            count += conn.execute(
                """INSERT INTO conditions (code_system,code,catalog_version,display_name,source_url,review_status)
                   VALUES ('ICD-11-MMS',%s,%s,%s,%s,'draft') ON CONFLICT (code_system,code,catalog_version) DO NOTHING""",
                (item["code"], release, item["title"], item["uri"]),
            ).rowcount
        conn.execute(
            """INSERT INTO directory_import_runs
               (source,dataset_key,source_url,license_name,checksum_sha256,accepted_count,stats)
               VALUES ('icd11',%s,'https://icd.who.int/icdapi/','CC BY-ND 3.0 IGO',%s,%s,%s)""",
            (release, digest, len(records), Jsonb({"drafts_added": count, "submitted": len(records)})),
        )
        return {"status": "published_drafts", "submitted": len(records), "drafts_added": count}
