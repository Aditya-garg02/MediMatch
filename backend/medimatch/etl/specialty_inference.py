"""Repeatable OSM name inference. A name supplies a search lead, not a department verification."""
import csv
from datetime import UTC, datetime
import gzip
from pathlib import Path
import re

from psycopg.types.json import Jsonb

from .publish import connection, import_lock

VERSION = "facility-names-1"
TERMS = {
    "ophthalmology": r"eye|eyes|netralaya|netra|ophthal\w*|नेत्र|आँख|अक्षि|கண்|కంటి|కన్ను",
    "physiotherapy": r"physio\w*|rehab\w*|फिजियो\w*|फिज़ियो\w*|भौतिक चिकित्सा|மூட்டு",
    "dentistry": r"dental|dentist\w*|orthodont\w*|दंत|दन्त|दाँत|பல்|దంత",
    "ent": r"ent|ear nose|otorhin\w*|otolaryn\w*|नाक कान|कान नाक",
    "orthopaedics": r"ortho(?!dont)\w*|bone|bones|joint|fracture|हड्डी|अस्थि",
    "dermatology": r"derma\w*|skin|cutaneous|त्वचा|चर्म",
    "obstetrics-gynaecology": r"matern\w*|gyn[ae]*c\w*|obstet\w*|ivf|fertility|mahila|महिला|प्रसूति|स्त्री",
    "paediatrics": r"pa?ediatr\w*|child\w*|kids|बाल रोग|शिशु|बच्चों",
    "cardiology": r"cardiac|cardio\w*|heart|हृदय|दिल",
    "urology": r"urol\w*|urinary|stone|मूत्र|पथरी",
    "nephrology": r"nephro\w*|kidney|renal|dialysis|गुर्दा|किडनी|वृक्क",
    "psychiatry": r"psychiatr\w*|mental|मनोरोग|मानसिक",
    "oncology": r"cancer|oncol\w*|tumou?r|कैंसर|कर्क",
    "neurology": r"neuro\w*|brain|nerve|मस्तिष्क|न्यूरो",
    "endocrinology": r"endocrin\w*|thyroid|diabet\w*|मधुमेह|शुगर|थायराइड",
    "pulmonology": r"pulmo\w*|chest|lung|respirat\w*|फेफड़ा|छाती",
    "gastroenterology": r"gastro\w*|liver|digestive|पेट रोग|यकृत",
    "primary-care": r"primary health|community health|general hospital|general clinic|phc|chc|प्राथमिक स्वास्थ्य|सामुदायिक स्वास्थ्य",
}
PATTERNS = {code: re.compile(r"(?<!\w)(?:" + words + r")(?!\w)", re.I) for code, words in TERMS.items()}


def infer(name: str) -> list[dict]:
    tags = []
    for code, pattern in PATTERNS.items():
        match = pattern.search(name)
        if code == "physiotherapy" and re.search(r"addiction|drug|alcohol|psychiatr", name, re.I) and not re.search(r"physio|physical therapy", name, re.I):
            continue
        if match:
            tags.append({"code": code, "confidence": 0.65 if code != "primary-care" else 0.5,
                         "method": "facility_name", "matchedText": match.group(), "version": VERSION})
    return tags


def refresh(database: str, snapshot: Path | None = None) -> dict:
    regions = {}
    if snapshot:
        with gzip.open(snapshot / "osm-facilities.csv.gz", "rt", encoding="utf-8", newline="") as stream:
            regions = {r["external_id"]: (r["state"] or None, r["district"] or None) for r in csv.DictReader(stream)}
    observed = datetime.now(UTC)
    with connection(database) as conn, conn.transaction():
        import_lock(conn)
        # Delete only tags owned by this inference version. Explicit OSM/partner tags survive.
        conn.execute("DELETE FROM facility_specialties WHERE inferred AND evidence->>'version'=%s", (VERSION,))
        rows = conn.execute(
            """SELECT h.id,h.display_name,fs.external_id,fs.source_url,fs.last_seen_at
               FROM hospitals h JOIN LATERAL (
                 SELECT external_id,source_url,last_seen_at FROM facility_sources
                 WHERE hospital_id=h.id AND source='osm' ORDER BY external_id LIMIT 1
               ) fs ON true WHERE h.is_published"""
        ).fetchall()
        batch = []
        for row in rows:
            for tag in infer(row["display_name"]):
                batch.append((row["id"], tag["code"], tag["confidence"],
                              Jsonb({**tag, "sourceUrl": row["source_url"],
                                     "sourceObservedOn": row["last_seen_at"].date().isoformat()}), observed))
        with conn.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO facility_specialties(hospital_id,specialty_code,source,confidence,evidence,inferred,checked_at)
                   VALUES (%s,%s,'osm',%s,%s,true,%s)
                   ON CONFLICT (hospital_id,specialty_code,source) DO NOTHING""", batch)
            if regions:
                cursor.executemany(
                    "UPDATE hospitals SET directory_state=%s,directory_district=%s WHERE id=%s",
                    [(regions[r["external_id"]][0], regions[r["external_id"]][1], r["id"])
                     for r in rows if r["external_id"] in regions])
        counts = conn.execute(
            """SELECT COALESCE(h.directory_state,'Unassigned') AS state,count(*) AS facilities,
                  count(*) FILTER (WHERE EXISTS (SELECT 1 FROM facility_specialties f WHERE f.hospital_id=h.id)) AS tagged,
                  count(*) FILTER (WHERE EXISTS (SELECT 1 FROM facility_specialties f WHERE f.hospital_id=h.id AND f.inferred)) AS name_inferred
               FROM hospitals h WHERE h.is_published GROUP BY 1 ORDER BY 1"""
        ).fetchall()
    total = sum(r["facilities"] for r in counts)
    tagged = sum(r["tagged"] for r in counts)
    for row in counts:
        row["coveragePercent"] = round(100 * row["tagged"] / row["facilities"], 2)
    return {"version": VERSION, "facilities": total, "tagged": tagged,
            "coveragePercent": round(100 * tagged / total, 2) if total else 0, "byState": counts}
