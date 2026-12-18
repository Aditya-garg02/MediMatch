from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from io import TextIOWrapper
from math import cos, hypot, isfinite, radians
from pathlib import Path
import re
from unicodedata import category, normalize

import ijson
from shapely.errors import ShapelyError
from shapely.geometry import shape

from .sources import member


OSM_ID = re.compile(r"(?:node|way|relation)/[1-9]\d{0,14}")
PIN = re.compile(r"[1-9][0-9]{5}")
PHONE = re.compile(r"\+?[0-9][0-9 ()-]{5,29}")
SPECIALTIES = {
    "general": "primary-care", "general_practice": "primary-care", "endocrinology": "endocrinology",
    "cardiology": "cardiology", "cardiac_surgery": "cardiothoracic-surgery",
    "cardiothoracic_surgery": "cardiothoracic-surgery", "oncology": "oncology",
    "medical_oncology": "medical-oncology", "surgical_oncology": "surgical-oncology",
    "radiation_oncology": "radiation-oncology",
    "urology": "urology",
    "dermatology": "dermatology",
    "nephrology": "nephrology",
    "ent": "ent", "otolaryngology": "ent", "otorhinolaryngology": "ent",
    "orthopaedics": "orthopaedics", "orthopedics": "orthopaedics",
    "paediatrics": "paediatrics", "pediatrics": "paediatrics",
    "obstetrics": "obstetrics-gynaecology", "gynaecology": "obstetrics-gynaecology", "gynecology": "obstetrics-gynaecology", "obstetrics_and_gynaecology": "obstetrics-gynaecology", "obstetrics_and_gynecology": "obstetrics-gynaecology",
    "psychiatry": "psychiatry",
    "neurology": "neurology",
    "ophthalmology": "ophthalmology",
    "gastroenterology": "gastroenterology",
    "pulmonology": "pulmonology", "pneumology": "pulmonology", "respiratory_medicine": "pulmonology",
    "general_surgery": "general-surgery", "surgery": "general-surgery",
    "rheumatology": "rheumatology",
    "dentistry": "dentistry", "dentist": "dentistry", "dental": "dentistry",
    "haematology": "haematology", "hematology": "haematology",
    "neurosurgery": "neurosurgery",
    "geriatrics": "geriatrics",
    "infectious_diseases": "infectious-diseases", "infectious_disease": "infectious-diseases",
    "rehabilitation": "rehabilitation", "physical_and_rehabilitation_medicine": "rehabilitation",
    "physiotherapy": "physiotherapy", "physical_therapy": "physiotherapy",
}
GENERIC_NAMES = {"government hospital", "hospital", "clinic", "community health centre", "primary health centre"}


def label(value: object, limit: int = 160) -> str:
    if not isinstance(value, str):
        return ""
    value = normalize("NFKC", value)
    return " ".join("".join(" " if ch.isspace() else ch for ch in value
                            if ch.isspace() or category(ch) not in {"Cc", "Cf", "Cs"}).split())[:limit]


def fold(value: str) -> str:
    no_marks = "".join(ch for ch in normalize("NFKD", value.casefold()) if not category(ch).startswith("M"))
    return " ".join("".join(ch if ch.isalnum() else " " for ch in no_marks).split())


STATE_ALIASES = {
    "andaman and nicobar": "Andaman and Nicobar Islands", "andaman nicobar islands": "Andaman and Nicobar Islands",
    "andaman and nicobar islands": "Andaman and Nicobar Islands", "orissa": "Odisha",
    "pondicherry": "Puducherry", "uttaranchal": "Uttarakhand", "nct of delhi": "Delhi",
    "national capital territory of delhi": "Delhi", "dadra and nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
    "daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
    "dadra nagar haveli daman diu": "Dadra and Nagar Haveli and Daman and Diu",
    "telengana": "Telangana", "jammu kashmir": "Jammu and Kashmir",
}


def canonical_state(value: str, by_name: dict[str, str]) -> str:
    key = fold(value)
    return STATE_ALIASES.get(key) or by_name.get(key, "")


def india_point(lat, lon) -> tuple[float, float] | None:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError, OverflowError):
        return None
    if not (isfinite(lat) and isfinite(lon) and 6 <= lat <= 38 and 67 <= lon <= 98):
        return None
    return round(lat, 7), round(lon, 7)


@dataclass(frozen=True)
class Facility:
    external_id: str
    canonical_id: str
    kind: str
    name: str
    address: str
    state: str
    district: str
    lat: float
    lon: float
    specialties: str
    phone: str = ""


@dataclass(frozen=True)
class Locality:
    code: str
    name: str
    district: str
    state: str
    pin: str
    lat: float
    lon: float


def admin_index(path: Path) -> dict[str, str]:
    rows = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("IN."):
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) >= 3:
                    name = label(parts[2] or parts[1])
                    rows[parts[0]] = STATE_ALIASES.get(fold(name), name)
    return rows


def representative(geometry: dict) -> tuple[float, float] | None:
    if geometry.get("type") == "Point":
        coords = geometry.get("coordinates")
        return india_point(coords[1], coords[0]) if isinstance(coords, list) and len(coords) >= 2 else None
    if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        return None
    try:
        point = shape(geometry).representative_point()
        return india_point(point.y, point.x) if not point.is_empty else None
    except (ShapelyError, TypeError, ValueError, IndexError):
        return None


def facility_rows(archive: Path, states: dict[str, str]) -> tuple[list[Facility], dict]:
    stats = Counter()
    state_index = {fold(v): v for v in states.values()}
    records: dict[str, Facility] = {}
    with member(archive, "health_facilities.geojson", 650_000_000) as stream:
        for feature in ijson.items(stream, "features.item", use_float=True):
            stats["input"] += 1
            tags = feature.get("properties") or {}
            ref = label(tags.get("id"), 40)
            if tags.get("adm0_pcode") != "IND" or not OSM_ID.fullmatch(ref):
                stats["invalid_source_or_id"] += 1
                continue
            kinds = {label(tags.get("amenity")).casefold(), label(tags.get("healthcare")).casefold()}
            if not kinds & {"hospital", "clinic"}:
                stats["outside_scope"] += 1
                continue
            if kinds == {"hospital", "clinic"}:
                stats["ambiguous_type"] += 1
                continue
            coords = representative(feature.get("geometry") or {})
            name = label(tags.get("name_en")) or label(tags.get("name"))
            if not name or not coords:
                stats["missing_name_or_location"] += 1
                continue
            lat, lon = coords
            state = canonical_state(label(tags.get("adm1_name")), state_index)
            district = label(tags.get("adm2_name"))
            address = label(tags.get("addr_full"), 300) or ", ".join(dict.fromkeys(
                entry for entry in (label(tags.get("addr_city")), district, state) if entry))
            codes = {SPECIALTIES[key] for part in label(tags.get("healthcare_speciality"), 500).split(";")
                     if (key := part.strip().casefold()) in SPECIALTIES}
            candidate_phone = label(tags.get("contact_phone") or tags.get("contact:phone") or tags.get("phone"), 30)
            phone = candidate_phone if PHONE.fullmatch(candidate_phone) else ""
            row = Facility(ref, ref, "hospital" if "hospital" in kinds else "clinic", name, address,
                           state, district, lat, lon, "|".join(sorted(codes)), phone)
            other = records.get(ref)
            if other:
                stats["duplicate_osm_id"] += 1
                row = max((row, other), key=lambda entry: (bool(entry.state), bool(entry.address),
                                                           len(entry.specialties), bool(entry.phone),
                                                           entry.name, entry.address, entry.lat, entry.lon))
            records[ref] = row
    # Merge only matching non-generic names and addresses within 25 m. Keep every source ID as an alias.
    bins = defaultdict(list)
    merged = []
    for entry in sorted(records.values(), key=lambda row: row.external_id):
        name, address = fold(entry.name), fold(entry.address)
        if not name or name in GENERIC_NAMES or len(name) < 8 or not entry.state:
            merged.append(entry)
            continue
        col, row = int(entry.lon * 3000), int(entry.lat * 3000)
        key = (entry.kind, entry.state, name, address)
        canonical = entry.external_id
        for x, y in ((col + dx, row + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
            for previous in bins[(*key, x, y)]:
                if hypot(entry.lat - previous.lat, (entry.lon - previous.lon) * cos(radians(entry.lat))) * 111_200 <= 25:
                    canonical = min(canonical, previous.external_id)
        if canonical == entry.external_id:
            bins[(*key, col, row)].append(entry)
        else:
            stats["merged_nearby_aliases"] += 1
        merged.append(Facility(entry.external_id, canonical, entry.kind, entry.name, entry.address, entry.state,
                               entry.district, entry.lat, entry.lon, entry.specialties, entry.phone))
    stats["accepted"] = sum(row.external_id == row.canonical_id for row in merged)
    stats["accepted_source_ids"] = len(merged)
    stats["by_state"] = dict(sorted(Counter(row.state or "Unassigned" for row in merged if row.external_id == row.canonical_id).items()))
    stats["by_kind"] = dict(sorted(Counter(row.kind for row in merged if row.external_id == row.canonical_id).items()))
    return merged, dict(stats)


def locality_rows(archive: Path, states: dict[str, str], districts: dict[str, str]) -> tuple[list[Locality], dict]:
    stats = Counter()
    picked = {}
    with member(archive, "IN.txt", 180_000_000) as stream:
        for line in TextIOWrapper(stream, encoding="utf-8"):
            stats["input"] += 1
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 19 or fields[8] != "IN" or fields[6] != "P" or fields[7] in {"PPLH", "PPLQ", "PPLW"}:
                continue
            identifier, name = fields[0], label(fields[2] or fields[1])
            state = states.get("IN." + fields[10])
            district = districts.get("IN." + fields[10] + "." + fields[11], "")
            coords = india_point(fields[4], fields[5])
            if not (identifier.isascii() and identifier.isdigit() and len(identifier) <= 12 and name and state and coords):
                stats["invalid_or_unassigned"] += 1
                continue
            entry = Locality("gn:" + identifier, name, district, state, "", *coords)
            # Match duplicate place names only at the same source location and administrative labels.
            key = (fold(name), state, district, round(entry.lat, 4), round(entry.lon, 4))
            if key in picked:
                stats["duplicates"] += 1
            picked[key] = min(entry, picked[key], key=lambda item: item.code) if key in picked else entry
    return summarize_places(picked.values(), stats)


def postal_rows(archive: Path, states: dict[str, str]) -> tuple[list[Locality], dict]:
    stats = Counter()
    state_index = {fold(v): v for v in states.values()}
    picked = {}
    with member(archive, "IN.txt", 35_000_000) as stream:
        for line in TextIOWrapper(stream, encoding="utf-8"):
            stats["input"] += 1
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) < 11 or fields[0] != "IN" or not PIN.fullmatch(fields[1]):
                stats["invalid"] += 1
                continue
            pin, name, district = fields[1], label(fields[2]), label(fields[5])
            state = canonical_state(label(fields[3]), state_index) or states.get("IN." + fields[4])
            # GeoNames postal rows still use the former state for these explicitly named districts.
            if state == "Jammu and Kashmir" and fold(district) in {"leh", "kargil"}:
                state = "Ladakh"
            coords = india_point(fields[9], fields[10])
            if not (name and state and coords):
                stats["missing_label_or_point"] += 1
                continue
            # Keep disambiguated office candidates when the same PIN has multiple locations.
            normalized = (pin, fold(name), state, fold(district), round(coords[0], 4), round(coords[1], 4))
            suffix = sha256(repr(normalized).encode()).hexdigest()[:18]
            entry = Locality(f"pin:{pin}:{suffix}", name, district, state, pin, *coords)
            if entry.code in picked:
                stats["duplicates"] += 1
            picked[entry.code] = entry
    rows, summary = summarize_places(picked.values(), stats)
    return rows, {**summary, "unique_pins": len({item.pin for item in rows})}


def summarize_places(items, stats: Counter) -> tuple[list[Locality], dict]:
    rows = sorted(items, key=lambda item: item.code)
    return rows, {**dict(stats), "accepted": len(rows), "by_state": dict(sorted(Counter(row.state for row in rows).items()))}
