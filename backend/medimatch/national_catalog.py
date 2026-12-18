from datetime import date, timedelta
from difflib import SequenceMatcher
import json
from itertools import combinations
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

ROOT = Path(__file__).parent
REVIEW_DAYS = 365
PIN = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["official_service", "specialty_network", "official_details", "accreditation"]
    label: str = Field(min_length=1)
    url: HttpUrl
    checkedOn: date


class Accreditation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: str
    validFrom: date
    validThrough: date
    specialtyCodes: list[str] = Field(min_length=1)


class AreaLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=6, le=38)
    longitude: float = Field(ge=67, le=98)
    sourceUrl: HttpUrl


class CareTeamMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    specialtyCode: str
    sourceUrl: HttpUrl
    checkedOn: date


class Center(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    city: str
    state: str
    address: str | None = None
    needCodes: list[str]
    specialtyCodes: list[str] = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
    focusCodes: list[str] = Field(default_factory=list)
    ownership: Literal["government", "private"] | None = None
    phone: str | None = None
    website: HttpUrl | None = None
    emergency24x7: bool | None = None
    ambulance: bool | None = None
    pmjay: bool | None = None
    beds: int | None = Field(default=None, gt=0)
    nabl: bool | None = None
    osmId: str | None = Field(default=None, pattern=r"^(node|way|relation)/[1-9]\d*$")
    areaLocation: AreaLocation | None = None
    careTeam: list[CareTeamMember] = Field(default_factory=list, max_length=20)
    nabh: Accreditation | None = None

    @model_validator(mode="after")
    def verify_evidence(self):
        types = {entry.type for entry in self.evidence}
        if not types.intersection({"official_service", "specialty_network"}):
            raise ValueError("Every center needs published department or network evidence.")
        if any(entry.checkedOn > date.today() for entry in self.evidence):
            raise ValueError("Evidence check date cannot be in the future.")
        if not set(self.focusCodes) <= set(self.specialtyCodes):
            raise ValueError("Focused departments must match documented specialties.")
        if any(member.specialtyCode not in self.specialtyCodes or member.checkedOn > date.today()
               for member in self.careTeam):
            raise ValueError("Care team links must match a documented specialty and a past or current check date.")
        if self.nabh and (
            not any(entry.type == "accreditation" and entry.url.host in {"nabh.co", "portal.nabh.co"}
                    for entry in self.evidence)
            or self.nabh.validFrom > self.nabh.validThrough
            or not set(self.nabh.specialtyCodes) <= set(self.specialtyCodes)
        ):
            raise ValueError("NABH scope must match documented specialties and have an issuer source.")
        return self


def load_catalog() -> dict:
    catalog = json.loads((ROOT / "care_catalog.json").read_text(encoding="utf-8"))
    extra = json.loads((ROOT / "care_catalog_verified.json").read_text(encoding="utf-8"))
    catalog["needs"] += extra["needs"]
    catalog["centers"] += extra["centers"]
    centers = [Center.model_validate(item).model_dump(mode="json") for item in catalog["centers"]]
    for key in ("id", "osmId"):
        values = [item[key] for item in centers if item[key]]
        if len(values) != len(set(values)):
            raise ValueError(f"Duplicate center {key} in specialist catalog.")
    catalog["centers"] = centers
    return catalog


CATALOG = load_catalog()
OSM_CENTERS = {item["osmId"]: item for item in CATALOG["centers"] if item["osmId"]}


def normalized(value: str | None) -> str:
    return " ".join(re.findall(r"[^\W_]+", (value or "").casefold()))


def postal_code(address: str | None) -> str | None:
    match = PIN.search(address or "")
    return match.group() if match else None


def fresh(item: dict, today: date) -> bool:
    cutoff = today - timedelta(days=REVIEW_DAYS)
    return any(e["type"] in {"official_service", "specialty_network"}
               and cutoff <= date.fromisoformat(e["checkedOn"]) <= today for e in item["evidence"])


def accredited(item: dict, specialties: set[str], today: date) -> bool:
    cert = item.get("nabh")
    return bool(cert and specialties.intersection(cert["specialtyCodes"]) and
                date.fromisoformat(cert["validFrom"]) <= today <= date.fromisoformat(cert["validThrough"]) and
                any(e["type"] == "accreditation" and
                    today - timedelta(days=REVIEW_DAYS) <= date.fromisoformat(e["checkedOn"]) <= today
                    for e in item["evidence"]))


def center_candidates(specialties: set[str], care_need: str | None, today: date) -> list[dict]:
    return [item for item in CATALOG["centers"]
            if specialties.intersection(item["specialtyCodes"])
            and (care_need is None or care_need in item["needCodes"])
            and fresh(item, today)]


class NationalFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: str | None = Field(default=None, min_length=1, max_length=100)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    pinCode: str | None = Field(default=None, pattern=r"^[1-9][0-9]{5}$")
    ownership: Literal["government", "private"] | None = None
    nabhOnly: bool = False
    pmjayOnly: bool = False
    emergencyOnly: bool = False

    def facility_only(self) -> bool:
        return bool(self.state or self.city or self.pinCode or self.ownership or self.nabhOnly
                    or self.pmjayOnly or self.emergencyOnly)

    def matches(self, item: dict, current_scope: bool) -> bool:
        return (
            (self.state is None or normalized(item.get("state")) == normalized(self.state))
            and (self.city is None or normalized(item.get("city")) == normalized(self.city))
            and (self.pinCode is None or item.get("pinCode") == self.pinCode)
            and (self.ownership is None or item.get("ownership") == self.ownership)
            and (not self.nabhOnly or current_scope)
            and (not self.pmjayOnly or item.get("pmjay") is True)
            and (not self.emergencyOnly or item.get("emergency24x7") is True)
        )


def catalog_quality(today: date | None = None) -> dict:
    today = today or date.today()
    centers = CATALOG["centers"]
    possible_duplicates = []
    for a, b in combinations(centers, 2):
        # Surface candidates for review. Never merge distinct departments or campuses automatically.
        if not (postal_code(a["address"]) and postal_code(a["address"]) == postal_code(b["address"])):
            continue
        if SequenceMatcher(None, normalized(a["name"]), normalized(b["name"])).ratio() >= .8:
            possible_duplicates.append([a["id"], b["id"]])
    return {
        "totalCenters": len(centers),
        "statesCovered": len({item["state"] for item in centers}),
        "staleCenters": [item["id"] for item in centers if not fresh(item, today)],
        "possibleDuplicates": possible_duplicates,
        "missingFields": {field: sum(item[field] is None for item in centers)
                          for field in ("address", "phone", "ownership", "emergency24x7", "ambulance",
                                        "beds", "pmjay", "website", "nabh", "nabl", "osmId")},
    }
