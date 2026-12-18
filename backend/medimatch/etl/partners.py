from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, model_validator
from psycopg.types.json import Jsonb

from ..admin import CredentialInput, Doctor, Practice, identity, save_profile
from .normalize import india_point, label
from .publish import connection, import_lock


PARTNER_NAMESPACE = UUID("8d244f4b-4375-4ade-829e-7c38e2d9d6ed")
KEY = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$"


class FeedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartnerFacility(FeedModel):
    id: str = Field(pattern=KEY)
    name: str = Field(min_length=1, max_length=160)
    kind: Literal["clinic", "hospital"]
    address: str = Field(min_length=1, max_length=300)
    latitude: float
    longitude: float
    phone: str | None = Field(default=None, max_length=50)
    sourceUrl: HttpUrl


class PartnerPractice(FeedModel):
    facilityId: str = Field(pattern=KEY)
    sourceUrl: HttpUrl
    phone: str | None = Field(default=None, max_length=50)
    consultationFeeMinorUnits: int | None = Field(default=None, ge=0, le=2_147_483_647)


class PartnerDoctor(FeedModel):
    id: str = Field(pattern=KEY)
    name: str = Field(min_length=1, max_length=160)
    specialtyCodes: list[str] = Field(min_length=1, max_length=20)
    yearsExperience: int | None = Field(default=None, ge=0, le=110)
    gender: str | None = Field(default=None, max_length=60)
    languages: list[str] = Field(default_factory=list, max_length=20)
    profileSourceUrl: HttpUrl
    practices: list[PartnerPractice] = Field(min_length=1, max_length=50)
    credentials: list[CredentialInput] = Field(min_length=1, max_length=10)


class PartnerFeed(FeedModel):
    country: Literal["IN"]
    feedId: str = Field(pattern=KEY)
    permissionReference: str = Field(min_length=1, max_length=160)
    publisherUrl: HttpUrl
    suppliedAt: AwareDatetime
    facilities: list[PartnerFacility] = Field(max_length=5000)
    clinicians: list[PartnerDoctor] = Field(max_length=5000)
    withdrawnClinicianIds: list[str] = Field(default_factory=list, max_length=5000)

    @model_validator(mode="after")
    def validate_keys(self):
        facility_ids = {row.id for row in self.facilities}
        clinician_ids = {row.id for row in self.clinicians}
        withdrawals = set(self.withdrawnClinicianIds)
        if len(facility_ids) != len(self.facilities) or len(clinician_ids) != len(self.clinicians):
            raise ValueError("Duplicate IDs inside the clinic feed.")
        if clinician_ids & withdrawals or len(withdrawals) != len(self.withdrawnClinicianIds):
            raise ValueError("A clinician is duplicated or marked active and withdrawn.")
        credentials = [identity(cred.council, cred.registrationNumber) for doctor in self.clinicians
                       for cred in doctor.credentials]
        if len(credentials) != len(set(credentials)):
            raise ValueError("A credential is submitted more than once.")
        if self.suppliedAt > datetime.now(UTC):
            raise ValueError("A feed date cannot be in the future.")
        return self


def update_facilities(conn, feed: PartnerFeed):
    for site in feed.facilities:
        coords = india_point(site.latitude, site.longitude)
        name, address = label(site.name), label(site.address, 300)
        if not (coords and name and address):
            raise ValueError("A facility is missing a usable public location or name.")
        facility = uuid5(PARTNER_NAMESPACE, f"{feed.feedId}:facility:{site.id}")
        conn.execute(
            """INSERT INTO hospitals (id,kind,display_name,address,location,timezone,public_phone,source_url,checked_at,is_published)
               VALUES (%s,%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,'Asia/Kolkata',%s,%s,%s,true)
               ON CONFLICT (id) DO UPDATE SET kind=excluded.kind, display_name=excluded.display_name,
                   address=excluded.address,location=excluded.location,public_phone=excluded.public_phone,
                   source_url=excluded.source_url,checked_at=excluded.checked_at,is_published=true""",
            (facility, site.kind, name, address, coords[1], coords[0], site.phone, str(site.sourceUrl), feed.suppliedAt),
        )
        conn.execute(
            """INSERT INTO facility_sources (hospital_id,source,external_id,source_url,last_seen_at)
               VALUES (%s,'clinic_partner',%s,%s,%s)
               ON CONFLICT (source,external_id) DO UPDATE SET source_url=excluded.source_url,last_seen_at=excluded.last_seen_at""",
            (facility, f"{feed.feedId}:{site.id}", str(site.sourceUrl), feed.suppliedAt),
        )


def stage_doctor(conn, feed: PartnerFeed, item: PartnerDoctor) -> bool:
    existing = conn.execute(
        "SELECT doctor_id,content_sha256 FROM clinic_feed_doctors WHERE feed_id=%s AND external_id=%s",
        (feed.feedId, item.id),
    ).fetchone()
    digest = sha256(item.model_dump_json().encode()).hexdigest()
    if existing and existing["content_sha256"] == digest:
        return False
    doctor_id = existing["doctor_id"] if existing else uuid5(PARTNER_NAMESPACE, f"{feed.feedId}:doctor:{item.id}")
    practices = []
    for site in item.practices:
        linked = conn.execute(
            "SELECT hospital_id FROM facility_sources WHERE source='clinic_partner' AND external_id=%s",
            (f"{feed.feedId}:{site.facilityId}",),
        ).fetchone()
        if not linked:
            raise ValueError("A clinician practice references a facility that is absent from its authorized feed.")
        fee = site.consultationFeeMinorUnits
        practices.append(Practice(facilityId=linked["hospital_id"], sourceUrl=site.sourceUrl, phone=site.phone,
                                  consultationFee=None if fee is None else {"currency": "INR", "minorUnits": fee}))
    if not existing:
        conn.execute("INSERT INTO doctors (id,display_name) VALUES (%s,%s)", (doctor_id, item.name))
    else:
        conn.execute("SELECT id FROM doctors WHERE id=%s FOR UPDATE", (doctor_id,))
        conn.execute(
            """UPDATE doctor_credentials SET verification_status='pending', verified_at=NULL, reviewed_by=NULL
               WHERE doctor_id=%s""", (doctor_id,),
        )
    # Keep the admin verification checks and publication rules in one place.
    payload = Doctor(name=item.name, specialtyCodes=item.specialtyCodes, gender=item.gender,
                     yearsExperience=item.yearsExperience, experienceAsOf=feed.suppliedAt.date(),
                     languages=item.languages, profileSourceUrl=item.profileSourceUrl, published=False,
                     practices=practices, credentials=item.credentials)
    save_profile(conn, doctor_id, payload)
    conn.execute(
        """INSERT INTO clinic_feed_doctors (feed_id,external_id,doctor_id,content_sha256) VALUES (%s,%s,%s,%s)
           ON CONFLICT (feed_id,external_id) DO UPDATE SET content_sha256=excluded.content_sha256""",
        (feed.feedId, item.id, doctor_id, digest),
    )
    return True


def partner_import(database: str, path: Path) -> dict:
    if path.stat().st_size > 25_000_000:
        raise ValueError("The clinic feed exceeds 25 MB.")
    raw = path.read_bytes()
    feed = PartnerFeed.model_validate_json(raw)
    digest = sha256(raw).hexdigest()
    with connection(database) as conn, conn.transaction():
        import_lock(conn)
        latest = conn.execute(
            """SELECT source_as_of,checksum_sha256 FROM directory_import_runs
               WHERE source='authorized_clinic' AND dataset_key=%s ORDER BY published_at DESC LIMIT 1""",
            (feed.feedId,),
        ).fetchone()
        if latest:
            if latest["checksum_sha256"] == digest:
                return {"status": "unchanged"}
            if latest["source_as_of"] and feed.suppliedAt < latest["source_as_of"]:
                raise ValueError("The authorized feed is older than the published feed.")
        update_facilities(conn, feed)
        draft_count = sum(stage_doctor(conn, feed, item) for item in feed.clinicians)
        withdrawn = 0
        for external_id in feed.withdrawnClinicianIds:
            marker = sha256(f"withdrawn:{external_id}".encode()).hexdigest()
            row = conn.execute(
                """UPDATE clinic_feed_doctors SET content_sha256=%s
                   WHERE feed_id=%s AND external_id=%s AND content_sha256<>%s RETURNING doctor_id""",
                (marker, feed.feedId, external_id, marker),
            ).fetchone()
            if row:
                conn.execute("UPDATE doctors SET is_published=false,revision=revision+1 WHERE id=%s", (row["doctor_id"],))
                withdrawn += 1
        counts = {"facilities": len(feed.facilities), "clinician_candidates": len(feed.clinicians),
                  "drafts_added_or_updated": draft_count, "withdrawn": withdrawn}
        conn.execute(
            """INSERT INTO directory_import_runs
               (source,dataset_key,source_url,license_name,source_as_of,checksum_sha256,accepted_count,stats)
               VALUES ('authorized_clinic',%s,%s,'permissioned',%s,%s,%s,%s)""",
            (feed.feedId, str(feed.publisherUrl), feed.suppliedAt, digest, len(feed.clinicians),
             Jsonb({**counts, "permission_reference": feed.permissionReference})),
        )
        return counts


def stale_checks(database: str, within_days: int = 30) -> dict:
    with connection(database) as conn:
        return conn.execute(
            """SELECT count(DISTINCT d.id) FILTER (WHERE c.verified_at IS NULL
                       OR c.verified_at<now()-interval '1 year'+%s*interval '1 day') AS registrations_due,
                      (SELECT count(*) FROM doctor_practices p JOIN doctors d2 ON d2.id=p.doctor_id WHERE d2.is_published
                        AND (p.checked_at IS NULL OR p.checked_at<now()-interval '1 year'+%s*interval '1 day'))
                          AS practice_affiliations_due
               FROM doctors d LEFT JOIN doctor_credentials c ON d.id=c.doctor_id AND c.verification_status='verified'
               WHERE d.is_published""", (within_days, within_days),
        ).fetchone()
