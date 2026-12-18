from datetime import UTC, date, datetime
from difflib import SequenceMatcher
from math import asin, cos, radians, sin, sqrt
import re
from typing import Annotated, Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
import httpx
from pydantic import Field

from .auth import Input, Service, csrf_ok, current_member, principal
from .core import Problem
from .national_catalog import (
    CATALOG, OSM_CENTERS, NationalFilters, accredited, center_candidates, fresh, normalized, postal_code,
)
from .privacy import make_cursor, parse_cursor


router = APIRouter()
Label = Annotated[str, Field(min_length=1, max_length=160)]
GOOGLE = "https://places.googleapis.com/v1"
PLACE_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
PIN_CODE = re.compile(r"^[1-9][0-9]{5}$")
LOCALITY_ALIASES = {
    "dilli": "Delhi", "दिल्ली": "Delhi", "bombay": "Mumbai", "मुंबई": "Mumbai",
    "calcutta": "Kolkata", "कोलकाता": "Kolkata", "madras": "Chennai",
    "बेंगलुरु": "Bengaluru", "bangalore": "Bengaluru",
    "yamuna nagar": "Yamunanagar", "यमुनानगर": "Yamunanagar",
}
GOOGLE_FIELDS = "id,displayName,formattedAddress,location,types,googleMapsUri,websiteUri,nationalPhoneNumber,rating,userRatingCount,currentOpeningHours,attributions"


class Coordinate(Input):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class PinCenter(Input):
    kind: Literal["coordinate"]
    coordinates: Coordinate


class LocalityCenter(Input):
    kind: Literal["locality"]
    lookupId: Label


class Filters(Input):
    specialtyCode: Label | None = None
    minRating: float | None = Field(default=None, ge=0, le=5)
    minYearsExperience: int | None = Field(default=None, ge=0)
    maxFeeMinorUnits: int | None = Field(default=None, ge=0)
    openNow: bool | None = None
    gender: Label | None = None
    language: Label | None = None


class Search(Input):
    center: Annotated[PinCenter | LocalityCenter, Field(discriminator="kind")]
    radiusKm: int = Field(ge=1, le=50)
    listingType: Literal["all", "doctor", "hospital", "clinic"] = "all"
    filters: Filters = Field(default_factory=Filters)
    sort: Literal["recommended", "distance", "rating", "experience", "fee"] = "recommended"
    limit: int = Field(default=20, ge=1, le=50)
    cursor: str | None = Field(default=None, max_length=2048)


def maps_link(name: str, address: str | None) -> str:
    return "https://www.google.com/maps/search/?" + urlencode({"api": "1", "query": ", ".join(filter(None, (name, address)))})


def distance(origin: Coordinate, lat: float, lng: float) -> float:
    a, b = radians(origin.latitude), radians(lat)
    h = sin((b - a) / 2) ** 2 + cos(a) * cos(b) * sin(radians(lng - origin.longitude) / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(min(h, 1)))


def source(name: str, state: str, attribution: str | None = None, data_as_of=None) -> dict:
    return {"source": name, "status": state, "dataAsOf": data_as_of, "attribution": attribution}


def canonical_specialties(conn, code: str | None = None):
    return conn.execute("SELECT code,name FROM specialties WHERE (%s::text IS NULL OR code=%s) ORDER BY name", (code, code)).fetchall()


@router.get("/directory/specialties")
def specialties(svc: Service):
    with svc.transaction() as conn:
        return canonical_specialties(conn)


@router.get("/directory/localities")
def localities(svc: Service, request: Request, q: Annotated[str, Query(min_length=2, max_length=100)]):
    svc.rate("localities", principal(request), 120)
    term, *qualifiers = (" ".join(part.split()) for part in q.split(","))
    term = LOCALITY_ALIASES.get(term.casefold(), term)
    compact = term.replace(" ", "")
    if PIN_CODE.fullmatch(compact):
        term = compact
    qualifiers = [part for part in qualifiers if part and part.casefold() != "india"]
    if len(term) < 2:
        return {"items": []}
    with svc.transaction() as conn:
        projection = """SELECT code AS "lookupId",name AS label,district,state AS "stateOrUnionTerritory",
                        pin_code AS "pinCode" FROM directory_localities"""
        # Apply district, state, and PIN qualifiers to the indexed name or PIN lookup.
        area_filter = " AND lower(%s) IN (lower(district),lower(state),pin_code)" * len(qualifiers)
        if PIN_CODE.fullmatch(term):
            rows = conn.execute(
                projection + " WHERE pin_code=%s" + area_filter + " ORDER BY name,state,code LIMIT 20",
                (term, *qualifiers),
            ).fetchall()
        else:
            prefix = term.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            same_name = "replace(lower(name), ' ', '') = replace(lower(%s), ' ', '')"
            rank = f""" ORDER BY ({same_name}) DESC, (pin_code IS NOT NULL),
                        (lower(name)=lower(%s)) DESC,name,state,code LIMIT 20"""
            rows = conn.execute(
                projection + f" WHERE (lower(name) LIKE lower(%s) ESCAPE '!' OR {same_name})" + area_filter + rank,
                (prefix, term, *qualifiers, term, term),
            ).fetchall()
            if not rows:
                rows = conn.execute(
                    projection + " WHERE strpos(lower(name),lower(%s))>0" + area_filter + rank,
                    (term, *qualifiers, term, term),
                ).fetchall()
    return {"items": rows}


def stored_hospital(row: dict, distance_km: float | None, specialty_labels: dict[str, str]):
    center = next((OSM_CENTERS[key] for key in row["osm_ids"] if key in OSM_CENTERS), None)
    center = center if center and fresh(center, date.today()) else None
    specialties = {item["code"]: item["name"] for item in row["facility_specialties"] or []}
    specialty_tags = {item["code"]: item for item in row["facility_specialties"] or []}
    if center:
        for code in center["specialtyCodes"]:
            if code in specialty_labels:
                specialties[code] = specialty_labels[code]
    info = row["opening_hours"]
    checked = row["checked_at"].date().isoformat() if row["checked_at"] else None
    origin = {"source": row["listing_source"], "url": row["source_url"], "checkedOn": checked}
    official_specialty = next((e for e in (center or {}).get("evidence", [])
                               if e["type"] in ("official_service", "specialty_network")), None)
    official_origin = ({"source": "official", "url": official_specialty["url"],
                        "checkedOn": official_specialty["checkedOn"]} if official_specialty else None)
    contact = next((e for e in (center or {}).get("evidence", []) if e["type"] == "official_details"), None)
    contact_origin = ({"source": "official", "url": contact["url"], "checkedOn": contact["checkedOn"]}
                      if contact else official_origin)
    display_address = center["address"] if center and center.get("address") else row["address"]
    display_phone = row["public_phone"] or (center or {}).get("phone")
    website = (center or {}).get("website") or row.get("public_website")
    field_sources = {field: origin for field in ("name", "address", "phone", "hours")
                     if row[{"name": "display_name", "address": "address", "phone": "public_phone",
                             "hours": "opening_hours"}[field]]}
    field_sources.update(row.get("osm_field_sources") or {})
    if specialties:
        field_sources["specialties"] = (official_origin
                                        if official_specialty and center
                                        and set(specialties) <= set(center["specialtyCodes"]) else origin)
    if center and center.get("address"):
        field_sources["address"] = contact_origin
    if center and center.get("phone") and not row["public_phone"]:
        field_sources["phone"] = contact_origin
    if (center or {}).get("website"):
        field_sources["website"] = contact_origin
    cert = (center or {}).get("nabh")
    accredited_codes = set(cert["specialtyCodes"]) if cert and accredited(center, set(specialties), date.today()) else set()
    return {
        "id": f"f:{row['id']}", "kind": row["kind"], "name": row["display_name"], "address": display_address,
        "coordinates": {"latitude": row["lat"], "longitude": row["lng"]}, "distanceKm": distance_km,
        "phone": display_phone, "website": website, "hours": None if not info else
        {"timezone": row["timezone"], "openNow": True if info.get("summary") == "24/7" else None, "summary": info.get("summary")},
        "rating": None, "googleMapsUrl": maps_link(row["display_name"], display_address),
        "source": row["listing_source"], "attribution": "© OpenStreetMap contributors" if row["listing_source"] == "osm" else None,
        "specialties": [{"code": code, "name": name,
                         "confidence": 0.9 if center
                         and code in center["specialtyCodes"] and official_specialty else
                         specialty_tags.get(code, {}).get("confidence") or
                         (0.7 if row["listing_source"] == "clinic_partner" else 0.5),
                         "inferred": specialty_tags.get(code, {}).get("inferred", False),
                         "matchedText": (specialty_tags.get(code, {}).get("tagEvidence") or {}).get("matchedText"),
                         "evidence": ({"source": "official", "url": official_specialty["url"],
                                        "checkedOn": official_specialty["checkedOn"]}
                                      if center
                                      and code in center["specialtyCodes"] and official_specialty else
                                      (specialty_tags.get(code, {}).get("tagEvidence") or {}).get("origin") or origin)}
                        for code, name in sorted(specialties.items(), key=lambda pair: pair[1])],
        "verifiedOn": checked,
        "sourceUrl": row["source_url"],
        "fieldSources": field_sources,
        "careTeam": current_care_team(center) if center else [],
        "_emergency": (center or {}).get("emergency24x7"),
        "_accreditationScope": accredited_codes,
    }


def current_care_team(center: dict) -> list[dict]:
    today = date.today()
    return [member for member in center["careTeam"]
            if 0 <= (today - date.fromisoformat(member["checkedOn"])).days <= 365]


def area_catalog_listing(center: dict, specialty_labels: dict[str, str]) -> dict:
    """An official facility with an area only, never an invented campus pin."""
    evidence = next(e for e in center["evidence"] if e["type"] in ("official_service", "specialty_network"))
    origin = {"source": "official", "url": evidence["url"], "checkedOn": evidence["checkedOn"]}
    scope = set(center["nabh"]["specialtyCodes"]) if center.get("nabh") and accredited(
        center, set(center["specialtyCodes"]), date.today()) else set()
    return {
        "id": f"c:{center['id']}", "kind": "hospital", "name": center["name"],
        "address": center["address"], "coordinates": None, "distanceKm": None,
        "locationPrecision": "area", "phone": center.get("phone"), "website": center.get("website"),
        "hours": None, "rating": None, "googleMapsUrl": maps_link(center["name"], center["address"]),
        "source": "official", "attribution": None, "verifiedOn": evidence["checkedOn"],
        "sourceUrl": evidence["url"],
        "careTeam": current_care_team(center),
        "specialties": [{"code": code, "name": specialty_labels[code], "confidence": 0.9,
                         "evidence": origin} for code in center["specialtyCodes"] if code in specialty_labels],
        "fieldSources": {field: origin for field, present in (
            ("name", center["name"]), ("address", center["address"]), ("phone", center.get("phone")),
            ("website", center.get("website")), ("specialties", center["specialtyCodes"])) if present},
        "_accreditationScope": scope,
    }


HOSPITAL_FIELDS = """h.*, ST_Y(h.location::geometry) AS lat, ST_X(h.location::geometry) AS lng,
    CASE WHEN EXISTS (SELECT 1 FROM facility_sources fs WHERE fs.hospital_id=h.id AND fs.source='clinic_partner')
         THEN 'clinic_partner' ELSE 'osm' END AS listing_source,
    ARRAY(SELECT fs.external_id FROM facility_sources fs
          WHERE fs.hospital_id=h.id AND fs.source='osm' ORDER BY fs.external_id) AS osm_ids,
    (SELECT jsonb_agg(tag ORDER BY tag->>'name') FROM (
      SELECT DISTINCT ON (s.code) jsonb_build_object('code',s.code,'name',s.name,
        'confidence',fs.confidence,'inferred',fs.inferred,'tagEvidence',fs.evidence) AS tag
      FROM specialties s JOIN facility_specialties fs ON fs.specialty_code=s.code
      WHERE fs.hospital_id=h.id ORDER BY s.code,fs.inferred,fs.confidence DESC NULLS LAST
    ) tags) AS facility_specialties"""
DOCTOR_SELECT = """SELECT d.id,d.display_name,d.years_experience,d.gender,d.languages,
    d.profile_source_url,d.profile_checked_at,p.hospital_id,p.fee_minor_units,
    p.currency,p.public_phone,p.opening_hours,
    p.source_url AS practice_source_url,
    (SELECT jsonb_agg(jsonb_build_object('code',s.code,'name',s.name) ORDER BY s.name)
     FROM doctor_specialties ds JOIN specialties s ON s.code=ds.specialty_code WHERE ds.doctor_id=d.id) AS specialties,
    (SELECT jsonb_agg(jsonb_build_object('council',c.council,'registrationNumber',c.registration_number,
        'qualifications',c.qualifications,'status',c.verification_status,'verifiedAt',c.verified_at,'sourceUrl',c.source_url))
     FROM doctor_credentials c WHERE c.doctor_id=d.id AND c.verification_status='verified'
       AND c.verified_at>now()-interval '1 year') AS credentials
    FROM doctors d JOIN doctor_practices p ON p.doctor_id=d.id WHERE d.is_published"""


def stored_doctor(row: dict, facility: dict):
    credentials = row["credentials"] or []
    verified = max((entry["verifiedAt"] for entry in credentials if entry.get("verifiedAt")), default=None)
    field_sources = dict(facility["fieldSources"])
    practice = {"source": "clinic_partner", "url": row["practice_source_url"], "checkedOn": None}
    profile = {"source": "clinic_partner", "url": row["profile_source_url"],
               "checkedOn": row["profile_checked_at"].date().isoformat() if row["profile_checked_at"] else None}
    for field, present in (("name", row["display_name"]), ("yearsExperience", row["years_experience"]),
                           ("gender", row["gender"]), ("languages", row["languages"]), ("specialties", row["specialties"])):
        if present:
            field_sources[field] = profile
    for field in ("phone", "hours", "consultationFee"):
        if (field == "phone" and row["public_phone"]) or (field == "hours" and row["opening_hours"]) or (field == "consultationFee" and row["fee_minor_units"] is not None):
            field_sources[field] = practice
    if credentials:
        field_sources["credentials"] = {"source": "medical_council", "url": credentials[0]["sourceUrl"],
                                        "checkedOn": verified.date().isoformat() if hasattr(verified, "date") else verified[:10]}
    return {
        **{key: value for key, value in facility.items() if key != "careTeam"},
        "id": f"d:{row['id']}:{row['hospital_id']}", "kind": "doctor",
        "practiceId": str(row["hospital_id"]), "name": row["display_name"], "facilityName": facility["name"],
        "specialties": [{**entry, "confidence": 0.7, "evidence": profile}
                        for entry in (row["specialties"] or [])], "credentials": credentials,
        "yearsExperience": row["years_experience"], "consultationFee": None if row["fee_minor_units"] is None
        else {"minorUnits": row["fee_minor_units"], "currency": row["currency"]},
        "phone": row["public_phone"] or facility["phone"], "hours": None if not row["opening_hours"] else
        {"timezone": "Asia/Kolkata", "openNow": None, "summary": row["opening_hours"].get("summary")},
        "gender": row["gender"], "languages": row["languages"],
        "source": "clinic_partner", "attribution": None,
        "verifiedOn": verified.date().isoformat() if hasattr(verified, "date") else verified[:10] if verified else None,
        "sourceUrl": row["practice_source_url"],
        "fieldSources": field_sources,
    }


def google_headers(svc, fields):
    return {"X-Goog-Api-Key": svc.settings.google_places_key.get_secret_value(), "X-Goog-FieldMask": fields}


def google_place(row: dict, kind: str, kilometers: float | None):
    hours = row.get("currentOpeningHours")
    name = row["displayName"]["text"]
    providers = [item.get("provider") for item in row.get("attributions", []) if item.get("provider")]
    checked = datetime.now(UTC).date().isoformat()
    origin = {"source": "google_places", "url": row.get("googleMapsUri"), "checkedOn": checked}
    return {
        "id": "g:" + row["id"], "kind": kind, "name": name, "address": row.get("formattedAddress"),
        "coordinates": row["location"], "distanceKm": kilometers, "phone": row.get("nationalPhoneNumber"),
        "hours": None if not hours else {"timezone": "Asia/Kolkata", "openNow": hours.get("openNow"),
                                         "summary": " | ".join(hours.get("weekdayDescriptions", []))[:1000] or None},
        "rating": None if row.get("rating") is None else {"score": row["rating"], "reviewCount": row.get("userRatingCount", 0),
                                                          "source": "google_places"},
        "googleMapsUrl": row.get("googleMapsUri"), "source": "google_places",
        "attribution": " · ".join(["Google Maps", *dict.fromkeys(providers)]), "specialties": [],
        "verifiedOn": checked, "website": row.get("websiteUri"),
        "sourceUrl": row.get("googleMapsUri"),
        "fieldSources": {field: origin for field, present in (
            ("name", name), ("address", row.get("formattedAddress")), ("phone", row.get("nationalPhoneNumber")),
            ("hours", hours), ("rating", row.get("rating")), ("website", row.get("websiteUri"))) if present},
    }


def nearby_google(svc, coord: Coordinate, radius: int, listing: str, specialty: str | None = None):
    if not svc.settings.google_places_key or listing == "doctor":
        return [], source("google_places", "not_requested")
    selected_types = {"hospital": ["hospital"], "clinic": ["medical_clinic"]}.get(listing, ["hospital", "medical_clinic"])
    try:
        if specialty:
            # Search relevance is a lead, not proof that a department exists.
            phrase = specialty.replace("-", " ")
            query = {"textQuery": f"{phrase} hospital clinic", "maxResultCount": 20,
                     "locationBias": {"circle": {"center": coord.model_dump(), "radius": radius * 1000}}}
            endpoint = "/places:searchText"
        else:
            query = {"includedTypes": selected_types, "maxResultCount": 20, "rankPreference": "DISTANCE",
                     "locationRestriction": {"circle": {"center": coord.model_dump(), "radius": radius * 1000}}}
            endpoint = "/places:searchNearby"
        result = httpx.post(
            GOOGLE + endpoint, headers=google_headers(svc, ",".join("places." + field for field in GOOGLE_FIELDS.split(","))),
            json=query, timeout=6,
        )
        result.raise_for_status()
        entries = []
        for row in result.json().get("places", []):
            loc = row["location"]
            km = distance(coord, loc["latitude"], loc["longitude"])
            if km <= radius and set(row.get("types", [])) & {"hospital", "medical_clinic"}:
                kind = "hospital" if "hospital" in row.get("types", []) else "clinic"
                if listing in ("all", kind):
                    entry = google_place(row, kind, round(km, 3))
                    if specialty:
                        entry["searchMatch"] = specialty
                    entries.append(entry)
        return entries, source("google_places", "live", "Google Maps")
    except httpx.HTTPStatusError as exc:
        return [], source("google_places", "quota_exceeded" if exc.response.status_code == 429 else "unavailable")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return [], source("google_places", "unavailable")


def meets(item: dict, filters: Filters) -> bool:
    comparisons = (
        (filters.specialtyCode, lambda wanted: wanted in {v["code"] for v in item["specialties"]}
         or item.get("searchMatch") == wanted),
        (filters.minRating, lambda wanted: (item["rating"] or {}).get("score", -1) >= wanted),
        (filters.minYearsExperience, lambda wanted: (item.get("yearsExperience") or 0) >= wanted
         and item.get("yearsExperience") is not None),
        (filters.maxFeeMinorUnits, lambda wanted: (item.get("consultationFee") or {}).get("minorUnits", float("inf")) <= wanted),
        (filters.openNow, lambda wanted: (item["hours"] or {}).get("openNow") is wanted),
        (filters.gender, lambda wanted: (item.get("gender") or "").casefold() == wanted.casefold()),
        (filters.language, lambda wanted: wanted.casefold() in {lang.casefold() for lang in item.get("languages", [])}),
    )
    return all(value is None or predicate(value) for value, predicate in comparisons)


def ranking_score(item: dict, specialty: str | None = None) -> float:
    tag = next((value for value in item["specialties"] if value["code"] == specialty), None)
    specialty_fit = (0.5 if not specialty else
                     tag.get("confidence", 0.7) if tag else
                     0.25 if item.get("searchMatch") == specialty else 0)
    km = item.get("distanceKm")
    proximity = max(0.0, 1 - km / 50) if km is not None else 0
    rating = item.get("rating") or {}
    count = max(0, rating.get("reviewCount") or 0)
    bayesian = ((3.5 * 20 + rating["score"] * count) / (20 + count) / 5) if count and rating.get("score") else 0
    open_now = int((item.get("hours") or {}).get("openNow") is True)
    emergency = int(item.get("_emergency") is True)
    accredited = int(bool(specialty and specialty in item.get("_accreditationScope", set())))
    checked = item.get("verifiedOn")
    freshness = 0
    if checked:
        age = (date.today() - date.fromisoformat(checked)).days
        freshness = 1 if 0 <= age <= 30 else 0.5 if 30 < age <= 365 else 0
    return (0.35 * specialty_fit + 0.20 * proximity + 0.15 * bayesian +
            0.10 * open_now + 0.10 * emergency + 0.05 * accredited + 0.05 * freshness)


def sort_entries(items, sort: str, specialty: str | None = None):
    if sort == "recommended":
        return sorted(items, key=lambda row: (-ranking_score(row, specialty),
                                               row.get("distanceKm") if row.get("distanceKm") is not None else float("inf"), row["id"]))
    keys = {
        "distance": lambda row: row["distanceKm"],
        "fee": lambda row: (row.get("consultationFee") or {}).get("minorUnits"),
        "rating": lambda row: (row["rating"] or {}).get("score"),
        "experience": lambda row: row.get("yearsExperience"),
    }
    def order(row):
        value = keys[sort](row)
        rank = -value if value is not None and sort in ("rating", "experience") else value
        km = row["distanceKm"] if row["distanceKm"] is not None else float("inf")
        return value is None, rank if rank is not None else 0, km, row["id"]
    return sorted(items, key=order)


def explain_listing(item: dict, specialty: str | None = None) -> dict:
    """Explain sourced evidence without describing a facility as clinically superior."""
    reasons = []
    codes = {entry["code"] for entry in item["specialties"]}
    if specialty and specialty in codes:
        tag = next(entry for entry in item["specialties"] if entry["code"] == specialty)
        reasons.append("Facility name suggests this specialty. Confirm the department."
                       if tag.get("inferred") else "Specialty documented by a source")
    elif specialty and item.get("searchMatch") == specialty:
        reasons.append("Matched a live specialty search; confirm the department")
    if item["distanceKm"] is not None:
        reasons.append(f"{item['distanceKm']:.1f} km straight-line distance")
    if item.get("locationPrecision") == "area":
        reasons.append("Hospital address verified. The exact distance is unavailable.")
    if item.get("rating"):
        rating = item["rating"]
        if rating.get("reviewCount", 0):
            reasons.append(f"Google rating from {rating['reviewCount']} reviews")
    if (item.get("hours") or {}).get("openNow") is True:
        reasons.append("Listed as open now")
    if item.get("_emergency") is True:
        reasons.append("24-hour emergency service documented by an official source")
    if specialty and specialty in item.get("_accreditationScope", set()):
        reasons.append("Current NABH scope documented for this specialty")
    if item.get("verifiedOn"):
        reasons.append(f"Source checked {item['verifiedOn']}")
    item["whyShown"] = reasons
    return item


def dedupe_live(local: list[dict], places: list[dict], specialty: str | None) -> list[dict]:
    """Hide only high-confidence same-campus duplicates; keep source records separate."""
    result = list(local)
    for place in places:
        duplicate = next((item for item in result
                          if item["kind"] == place["kind"]
                          and distance(Coordinate(**item["coordinates"]),
                                       place["coordinates"]["latitude"], place["coordinates"]["longitude"]) <= 0.1
                          and SequenceMatcher(None, re.sub(r"\W+", " ", item["name"].casefold()),
                                              re.sub(r"\W+", " ", place["name"].casefold())).ratio() >= 0.88),
                         None)
        if duplicate:
            if specialty and specialty in {value["code"] for value in duplicate["specialties"]}:
                continue
            result.remove(duplicate)
        result.append(place)
    return result


def same_area_facility(center: dict, listing: dict) -> bool:
    address = listing.get("address")
    pin = postal_code(center["address"])
    if listing["kind"] != "hospital" or not address or not pin or postal_code(address) != pin:
        return False
    name = normalized(center["name"]).removeprefix("the ")
    return name == normalized(listing["name"]).removeprefix("the ")


@router.post("/directory/search")
def search(payload: Search, request: Request, svc: Service):
    svc.rate("nearby", principal(request), 60)
    actor = None
    if request.headers.get("origin") == svc.settings.origin and request.headers.get("x-csrf-token"):
        try:
            member = current_member(request, svc)
            if csrf_ok(request, svc, member.session_id):
                actor = member.id
        except Problem:
            pass
    binding = svc.digest("search", payload.model_dump_json(exclude={"cursor"})).hex()
    after = parse_cursor(svc, "nearby", binding, payload.cursor)
    area_code = None
    with svc.transaction() as conn:
        if isinstance(payload.center, LocalityCenter):
            area_code = payload.center.lookupId
            row = conn.execute(
                """SELECT name,state,ST_Y(location::geometry) AS lat,ST_X(location::geometry) AS lng
                   FROM directory_localities WHERE code=%s""", (area_code,),
            ).fetchone()
            if not row:
                raise Problem(422, "locality_missing", "Select a current locality result or a map pin.")
            center = Coordinate(latitude=row["lat"], longitude=row["lng"])
            label = f"{row['name']}, {row['state']}"
        else:
            center = payload.center.coordinates
            label = "Selected location"
        # A coarse bounds guard. The verified service-area boundary is a later ETL dependency.
        if not (6 <= center.latitude <= 38 and 67 <= center.longitude <= 98):
            raise Problem(422, "service_area", "Choose a location in India.")
        rows = conn.execute(
            f"""WITH origin AS (SELECT ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography AS geo)
                SELECT {HOSPITAL_FIELDS}, ST_Distance(h.location,origin.geo) AS meters
                FROM hospitals h CROSS JOIN origin WHERE h.is_published
                AND ST_DWithin(h.location,origin.geo,%s)
                ORDER BY meters,h.id LIMIT 500""",
            (center.longitude, center.latitude, 50_000),
        ).fetchall()
        labels = {item["code"]: item["name"] for item in canonical_specialties(conn)}
        local = {row["id"]: stored_hospital(row, round(row["meters"] / 1000, 3), labels) for row in rows}
        observed_osm = conn.execute("SELECT max(last_seen_at) AS date FROM facility_sources WHERE source='osm'").fetchone()["date"]
        mapped = conn.execute("SELECT external_id,hospital_id FROM facility_sources WHERE source='google_places' AND hospital_id=ANY(%s::uuid[])",
                              (list(local),)).fetchall()
        doctors = conn.execute(DOCTOR_SELECT + " AND p.hospital_id=ANY(%s::uuid[]) ORDER BY d.id,p.hospital_id LIMIT 500",
                               (list(local),)).fetchall() if payload.listingType in ("all","doctor") else []
    local_candidates = [item for item in local.values()
                        if payload.listingType in ("all", item["kind"]) and meets(item, payload.filters)]
    if payload.listingType in ("all", "doctor"):
        local_candidates += [stored_doctor(row, local[row["hospital_id"]]) for row in doctors
                             if row["credentials"] and meets(stored_doctor(row, local[row["hospital_id"]]), payload.filters)]
    radii = sorted({payload.radiusKm, min(50, payload.radiusKm * 2), 50})
    effective_radius = next((radius for radius in radii
                             if sum(item["distanceKm"] <= radius for item in local_candidates) >= 5), radii[-1])
    places, google_state = nearby_google(svc, center, effective_radius, payload.listingType, payload.filters.specialtyCode)
    replaced = {item["hospital_id"] for item in mapped if "g:" + item["external_id"] in {p["id"] for p in places}}
    items = [item for identifier, item in local.items() if identifier not in replaced
             and payload.listingType in ("all", item["kind"]) and item["distanceKm"] <= effective_radius]
    items = dedupe_live(items, places, payload.filters.specialtyCode)
    items += [stored_doctor(row, local[row["hospital_id"]]) for row in doctors
                       if row["credentials"] and local[row["hospital_id"]]["distanceKm"] <= effective_radius]
    if payload.listingType in ("all", "hospital"):
        area_centers = (center_candidates({payload.filters.specialtyCode}, None, date.today())
                        if payload.filters.specialtyCode else
                        [entry for entry in CATALOG["centers"] if fresh(entry, date.today())])
        items += [area_catalog_listing(entry, labels) for entry in area_centers
                  if entry.get("areaLocation") and not entry.get("osmId")
                  and distance(center, entry["areaLocation"]["latitude"],
                               entry["areaLocation"]["longitude"]) <= effective_radius
                  and not any(same_area_facility(entry, listing) and meets(listing, payload.filters)
                              for listing in items)]
    filtered = sort_entries([explain_listing(row, payload.filters.specialtyCode)
                             for row in items if meets(row, payload.filters)], payload.sort, payload.filters.specialtyCode)
    if after:
        start = next((index + 1 for index, entry in enumerate(filtered) if entry["id"] == after), None)
        if start is None:
            raise Problem(422, "cursor_changed", "Listings changed. Start a new search.")
    else:
        start = 0
        if actor:
            with svc.transaction() as conn:
                conn.execute("""INSERT INTO searches (user_id,area_code,radius_km,result_count,expires_at)
                               SELECT id,%s,%s,%s,now()+interval '30 days' FROM users WHERE id=%s""",
                             (area_code, payload.radiusKm, len(filtered), actor))
    page = [{key: value for key, value in item.items() if not key.startswith("_")}
            for item in filtered[start:start + payload.limit]]
    next_cursor = make_cursor(svc, "nearby", binding, page[-1]["id"]) if start + len(page) < len(filtered) else None
    local_status = source("osm", "snapshot" if observed_osm else "unavailable", "© OpenStreetMap contributors", observed_osm)
    partner = source("clinic_partner", "snapshot" if any(i["source"] == "clinic_partner" for i in items) else "not_requested")
    unavailable = not items and not observed_osm and google_state["status"] in ("unavailable", "not_requested") and payload.listingType != "doctor"
    outcome = ("matches" if filtered else "sources_unavailable" if unavailable else
               "no_filter_matches" if items else "no_listings")
    mode = "google" if any(i["source"] == "google_places" for i in page) else "independent" if page else "list_only"
    return {"centerLabel": label, "radiusKm": effective_radius, "requestedRadiusKm": payload.radiusKm, "outcome": outcome,
            "coverage": "unavailable" if unavailable else "partial", "mapMode": mode,
            "sources": [google_state, local_status, partner,
                        source("official", "snapshot") if any(i["source"] == "official" for i in items)
                        else source("official", "not_requested")], "items": page, "nextCursor": next_cursor}


@router.get("/directory/listings/{listingId}")
def details(listingId: str, request: Request, svc: Service):
    svc.rate("listing-details", principal(request), 90)
    parts = listingId.split(":")
    if len(parts) == 2 and parts[0] == "c":
        center = next((item for item in CATALOG["centers"] if item["id"] == parts[1]
                       and item.get("areaLocation") and fresh(item, date.today())), None)
        if not center:
            raise Problem(404, "listing_missing", "The provider listing is unavailable.")
        with svc.transaction() as conn:
            labels = {item["code"]: item["name"] for item in canonical_specialties(conn)}
        listing = area_catalog_listing(center, labels)
        return {"listing": {key: value for key, value in listing.items() if not key.startswith("_")},
                "reviews": [], "source": source("official", "snapshot")}
    if len(parts) == 2 and parts[0] == "g" and PLACE_ID.fullmatch(parts[1]):
        if not svc.settings.google_places_key:
            raise Problem(503, "directory_unavailable", "Provider details are temporarily unavailable.")
        try:
            result = httpx.get(GOOGLE + "/places/" + parts[1], headers=google_headers(svc, GOOGLE_FIELDS + ",reviews"), timeout=6)
            if result.status_code == 404:
                raise Problem(404, "listing_missing", "The provider listing is unavailable.")
            result.raise_for_status()
            row = result.json()
            types = set(row.get("types", []))
            if not types & {"hospital", "medical_clinic"}:
                raise Problem(404, "listing_missing", "The provider listing is unavailable.")
            listing = google_place(row, "hospital" if "hospital" in row.get("types", []) else "clinic", None)
            reviews = [
                {"rating": x["rating"], "authorDisplayName": (x.get("authorAttribution") or {}).get("displayName"),
                 "authorUrl": (x.get("authorAttribution") or {}).get("uri"), "authorPhotoUrl": (x.get("authorAttribution") or {}).get("photoUri"),
                 "text": (x.get("text") or {}).get("text"), "publishedAt": x.get("publishTime")}
                for x in row.get("reviews", [])[:20]
            ]
            return {"listing": listing, "reviews": reviews, "source": source("google_places", "live", "Google Maps")}
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            raise Problem(503, "directory_unavailable", "Provider details are temporarily unavailable.") from None
    try:
        if parts[0] == "f" and len(parts) == 2:
            facility_id, doctor_id = UUID(parts[1]), None
        elif parts[0] == "d" and len(parts) == 3:
            doctor_id, facility_id = UUID(parts[1]), UUID(parts[2])
        else:
            raise ValueError()
    except ValueError:
        raise Problem(404, "listing_missing", "The provider listing is unavailable.") from None
    with svc.transaction() as conn:
        row = conn.execute(f"SELECT {HOSPITAL_FIELDS} FROM hospitals h WHERE h.id=%s AND h.is_published",
                           (facility_id,)).fetchone()
        if not row:
            raise Problem(404, "listing_missing", "The provider listing is unavailable.")
        labels = {item["code"]: item["name"] for item in canonical_specialties(conn)}
        listing = stored_hospital(row, None, labels)
        if doctor_id:
            doctor = conn.execute(DOCTOR_SELECT + " AND d.id=%s AND p.hospital_id=%s",
                                  (doctor_id, facility_id)).fetchone()
            if not doctor or not doctor["credentials"]:
                raise Problem(404, "listing_missing", "The provider listing is unavailable.")
            listing = stored_doctor(doctor, listing)
    return {"listing": {key: value for key, value in listing.items() if not key.startswith("_")}, "reviews": [],
            "source": source(listing["source"], "snapshot", listing["attribution"], row["checked_at"])}


SEARCH_FILLER = {"a", "an", "and", "for", "of", "the", "care", "doctor", "doctors", "specialist", "specialists",
                 "centre", "centres", "center", "centers", "clinic", "clinics", "hospital", "hospitals"}


def care_options(conn) -> list[dict]:
    """Include every registered specialty as well as curated multi-specialty care needs."""
    return [*CATALOG["needs"], *(
        {"code": row["code"], "name": row["name"], "specialtyCodes": [row["code"]],
         "aliases": CATALOG["specialtyAliases"].get(row["code"], [])}
        for row in canonical_specialties(conn)
    )]


def search_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


@router.get("/directory/care-needs")
def care_needs(svc: Service, q: Annotated[str | None, Query(min_length=2, max_length=80)] = None):
    terms = [word for word in search_words(q or "") if word not in SEARCH_FILLER]
    with svc.transaction() as conn:
        options = care_options(conn)
    items = []
    for option in options:
        words = search_words(" ".join([option["code"], option["name"], *option["aliases"]]))
        if all(any(word.startswith(term) or term == word + "s" for word in words) for term in terms):
            items.append({key: option[key] for key in ("code", "name", "specialtyCodes")})
    return {"items": items}


@router.get("/directory/specialist-centers")
def nationwide(
    request: Request, svc: Service, need: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    specialtyCode: Annotated[str | None, Query(min_length=1, max_length=160)] = None,
    listingType: Literal["all", "hospital", "doctor"] = "all",
    filters: Annotated[NationalFilters, Depends()] = NationalFilters(),
):
    svc.rate("national-directory", principal(request), 90)
    if bool(need) == bool(specialtyCode):
        raise Problem(422, "care_selection", "Choose one care need or specialty.")
    grouped_need = next((item for item in CATALOG["needs"] if item["code"] == need), None)
    if not grouped_need:
        with svc.transaction() as conn:
            if not canonical_specialties(conn, need or specialtyCode):
                raise Problem(422, "care_need_unknown", "Choose a supported care need.")
    specialty = set(grouped_need["specialtyCodes"] if grouped_need else [need or specialtyCode])
    today = date.today()
    centers = []
    focused_centers = set()
    linked_hospitals = set()
    if listingType != "doctor":
        candidates = center_candidates(specialty, need if grouped_need else None, today)
        with svc.transaction() as conn:
            points = conn.execute(
                """SELECT fs.external_id, fs.hospital_id, fs.source_url, fs.last_seen_at,
                          ST_Y(h.location::geometry) AS lat, ST_X(h.location::geometry) AS lng
                   FROM facility_sources fs JOIN hospitals h ON h.id=fs.hospital_id
                   WHERE fs.source='osm' AND h.is_published AND fs.external_id=ANY(%s::text[])""",
                ([item["osmId"] for item in candidates if item["osmId"]],),
            ).fetchall()
        positions = {row["external_id"]: row for row in points}
        for item in candidates:
            site = {key: value for key, value in item.items() if key not in {"osmId", "nabh", "focusCodes", "areaLocation"}}
            site["careTeam"] = current_care_team(item)
            address = item["address"]
            in_scope = accredited(item, specialty, today)
            site["pinCode"] = postal_code(address)
            if not filters.matches(site, in_scope):
                continue
            if (specialty.intersection(item["focusCodes"]) or
                    len(item["specialtyCodes"]) == 1):
                focused_centers.add(item["id"])
            position = positions.get(item["osmId"])
            site["coordinates"] = None
            if position:
                linked_hospitals.add(position["hospital_id"])
                site["coordinates"] = {"latitude": position["lat"], "longitude": position["lng"]}
                site["evidence"] = [*site["evidence"], {
                    "type": "community_mapping", "label": "OpenStreetMap campus coordinates",
                    "url": position["source_url"], "checkedOn": position["last_seen_at"].date().isoformat(),
                }]
            centers.append({**site, "kind": "hospital", "dataSource": "official",
                            "specialtyCodes": sorted(specialty.intersection(item["specialtyCodes"])),
                            "specialtyMatchConfidence": 0.9,
                            "nabhValidThrough": item["nabh"]["validThrough"] if in_scope else None,
                            "googleMapsUrl": maps_link(item["name"], address or item["city"])})
        if filters.facility_only():
            community_rows = []
        else:
            with svc.transaction() as conn:
                community_rows = conn.execute(
                    """SELECT h.id,h.display_name,h.address,h.source_url,
                          fs.last_seen_at,s.specialty_code,s.confidence,s.evidence AS tag_evidence,s.inferred,
                          ST_Y(h.location::geometry) AS lat, ST_X(h.location::geometry) AS lng
                   FROM hospitals h
                   JOIN facility_specialties s ON s.hospital_id=h.id AND s.source='osm'
                   JOIN facility_sources fs ON fs.hospital_id=h.id AND fs.source='osm'
                   WHERE h.is_published AND h.kind='hospital' AND s.specialty_code=ANY(%s::text[])
                     AND h.source_url IS NOT NULL
                     AND h.display_name !~* '^(hospital|clinic|health centre|primary health centre)$'
                   ORDER BY md5(h.id::text),h.id LIMIT 50""", (sorted(specialty),)
                ).fetchall()
        known = {item["name"].casefold() for item in centers}
        seen = set()
        for row in community_rows:
            if row["id"] in seen or row["id"] in linked_hospitals or row["display_name"].casefold() in known:
                continue
            seen.add(row["id"])
            name, address = row["display_name"], row["address"]
            centers.append({
                "id": f"osm:{row['id']}", "kind": "hospital", "dataSource": "openstreetmap",
                "name": name, "city": None, "state": None, "address": address, "needCodes": [],
                "pinCode": postal_code(address),
                "coordinates": {"latitude": row["lat"], "longitude": row["lng"]},
                "specialtyCodes": [row["specialty_code"]],
                "specialtyMatchConfidence": float(row["confidence"]) if row["confidence"] is not None else 0.5,
                "googleMapsUrl": maps_link(name, address),
                "evidence": [{"type": "community_mapping", "label":
                              ("Facility name suggests specialty: " + row["tag_evidence"]["matchedText"] +
                               ". Confirm the department." if row["inferred"] else
                               "OpenStreetMap specialty tag. Confirm facility details."),
                              "url": row["source_url"], "checkedOn": row["last_seen_at"].date().isoformat()}],
            })
    doctors = []
    if listingType != "hospital" and not filters.facility_only():
        with svc.transaction() as conn:
            rows = conn.execute(
                f"""WITH selected AS ({DOCTOR_SELECT}
                      AND EXISTS (SELECT 1 FROM doctor_specialties ds
                                  WHERE ds.doctor_id=d.id AND ds.specialty_code=ANY(%s::text[]))
                      AND p.source_url IS NOT NULL AND p.checked_at>now()-interval '1 year')
                    SELECT selected.*,h.display_name AS facility_name,h.address,h.checked_at,
                           p.source_url,p.checked_at AS practice_checked_at
                    FROM selected JOIN hospitals h ON h.id=selected.hospital_id
                    JOIN doctor_practices p ON p.doctor_id=selected.id AND p.hospital_id=h.id
                    WHERE h.is_published AND selected.credentials IS NOT NULL
                    ORDER BY selected.display_name,selected.id,h.id LIMIT 50""", (sorted(specialty),)
            ).fetchall()
        doctors = [{
            "kind": "doctor", "id": f"d:{r['id']}:{r['hospital_id']}", "name": r["display_name"],
            "facilityName": r["facility_name"], "address": r["address"],
            "specialties": r["specialties"] or [], "credentials": r["credentials"],
            "googleMapsUrl": maps_link(r["facility_name"], r["address"]),
            "evidence": [{"type": "practice_affiliation", "label": "Sourced specialist practice affiliation",
                          "url": r["source_url"], "checkedOn": r["practice_checked_at"].date().isoformat()}],
        } for r in rows]
    return {"scope": "IN", "coverage": "partial", "ordering": "specialty_focus_then_source",
            "items": sorted(centers, key=lambda item: (
                item["dataSource"] != "official", item["id"] not in focused_centers,
                not item.get("nabhValidThrough"), item["name"].casefold(),
            )) + doctors}
