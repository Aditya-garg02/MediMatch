from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Response
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import Field, HttpUrl

from .auth import Input, Service, admin_read, admin_write
from .core import Member, Problem, now
from .national_catalog import catalog_quality
from .privacy import CURSOR, PAGE_LIMIT, make_cursor, parse_cursor
from .reports import Idempotency, idempotency


router = APIRouter()
AdminRead = Annotated[Member, Depends(admin_read)]
AdminWrite = Annotated[Member, Depends(admin_write)]
Tag = Annotated[str, Header(alias="If-Match", min_length=3)]
Label = Annotated[str, Field(min_length=1, max_length=160)]


@router.get("/health/config")
def configuration_health(response: Response, svc: Service, member: AdminRead):
    from .doctor import config_status

    response.headers["Cache-Control"] = "no-store"
    return config_status(svc.settings)


class CredentialInput(Input):
    council: Label
    registrationNumber: Label
    qualifications: list[Label] = Field(max_length=20)
    sourceUrl: HttpUrl | None


class Fee(Input):
    minorUnits: int = Field(ge=0, le=2_147_483_647)
    currency: Literal["INR"]


class Practice(Input):
    facilityId: UUID
    consultationFee: Fee | None
    phone: Label | None
    sourceUrl: HttpUrl


class Doctor(Input):
    name: Label
    specialtyCodes: list[Label] = Field(max_length=20)
    yearsExperience: int | None = Field(ge=0, le=110)
    experienceAsOf: date | None
    gender: Label | None
    languages: list[Label] = Field(max_length=20)
    profileSourceUrl: HttpUrl
    published: bool
    practices: list[Practice] = Field(max_length=50)
    credentials: list[CredentialInput] = Field(max_length=10)


class CredentialReview(Input):
    council: Label
    registrationNumber: Label
    decision: Literal["verified", "inconclusive", "rejected"]
    evidenceUrl: HttpUrl


class IssueDecision(Input):
    status: Literal["resolved", "dismissed"]


def canonical(value: str) -> str:
    return " ".join(value.strip().split()).upper()


def identity(council: str, registration: str) -> tuple[str, str]:
    return canonical(council), canonical(registration)


def doctor_row(conn, doctor_id: UUID, lock=False):
    row = conn.execute("SELECT * FROM doctors WHERE id=%s" + (" FOR UPDATE" if lock else ""), (doctor_id,)).fetchone()
    if not row:
        raise Problem(404, "doctor_missing", "The doctor profile is unavailable.")
    return row


def public_profile(conn, row):
    doctor_id = row["id"]
    specialties = conn.execute("SELECT specialty_code AS code FROM doctor_specialties WHERE doctor_id=%s ORDER BY specialty_code",
                               (doctor_id,)).fetchall()
    practices = conn.execute("""SELECT hospital_id AS "facilityId",fee_minor_units,currency,public_phone AS phone,
                                source_url AS "sourceUrl" FROM doctor_practices WHERE doctor_id=%s ORDER BY hospital_id""",
                             (doctor_id,)).fetchall()
    credentials = conn.execute(
        """SELECT council,registration_number AS "registrationNumber",qualifications,verification_status AS status,
                  verified_at AS "verifiedAt",source_url AS "sourceUrl" FROM doctor_credentials
           WHERE doctor_id=%s ORDER BY council,registration_number""", (doctor_id,),
    ).fetchall()
    for site in practices:
        amount, currency = site.pop("fee_minor_units"), site.pop("currency")
        site["consultationFee"] = None if amount is None else {"minorUnits": amount, "currency": currency}
    return {"id": doctor_id, "profile": {
        "name": row["display_name"], "specialtyCodes": [s["code"] for s in specialties],
        "yearsExperience": row["years_experience"], "experienceAsOf": row["experience_as_of"], "gender": row["gender"],
        "languages": row["languages"], "profileSourceUrl": row["profile_source_url"],
        "published": row["is_published"], "practices": practices, "credentials": credentials,
    }}


def etag(row) -> str:
    return f'"{row["revision"]}"'


def match(row, revision):
    if revision != etag(row):
        raise Problem(412, "stale_doctor", "Reload the doctor profile before editing.")


def save_profile(conn, doctor_id: UUID, payload: Doctor):
    creds = {identity(c.council, c.registrationNumber): c for c in payload.credentials}
    sites = {p.facilityId: p for p in payload.practices}
    if len(creds) != len(payload.credentials) or len(sites) != len(payload.practices):
        raise Problem(422, "duplicate_profile_fields", "Credential and practice entries must be unique.")
    if any(not all(key) for key in creds) or not payload.name.strip():
        raise Problem(422, "invalid_doctor", "Provide a name and valid credential identifiers.")
    verified_before = conn.execute("SELECT * FROM doctor_credentials WHERE doctor_id=%s", (doctor_id,)).fetchall()
    for old in verified_before:
        k = (old["council"], old["registration_number"])
        if k not in creds:
            conn.execute("DELETE FROM doctor_credentials WHERE id=%s", (old["id"],))
    for (council, registration), item in creds.items():
        conn.execute(
            """INSERT INTO doctor_credentials (doctor_id,council,registration_number,qualifications,source_url,verification_status)
               VALUES (%s,%s,%s,%s,%s,'pending') ON CONFLICT (council,registration_number) DO UPDATE
               SET qualifications=excluded.qualifications,source_url=excluded.source_url,
                   verification_status='pending',verified_at=NULL,reviewed_by=NULL
               WHERE doctor_credentials.doctor_id=excluded.doctor_id
               AND (doctor_credentials.qualifications,doctor_credentials.source_url)
                   IS DISTINCT FROM (excluded.qualifications,excluded.source_url)""",
            (doctor_id, council, registration, item.qualifications, str(item.sourceUrl) if item.sourceUrl else None),
        )
        owner = conn.execute("SELECT doctor_id FROM doctor_credentials WHERE council=%s AND registration_number=%s",
                             (council, registration)).fetchone()
        if owner["doctor_id"] != doctor_id:
            raise Problem(409, "credential_conflict", "A registration is already linked to a profile.")
    conn.execute("DELETE FROM doctor_specialties WHERE doctor_id=%s", (doctor_id,))
    for specialty in sorted(set(payload.specialtyCodes)):
        conn.execute("INSERT INTO doctor_specialties (doctor_id,specialty_code) VALUES (%s,%s)", (doctor_id, specialty))
    conn.execute("DELETE FROM doctor_practices WHERE doctor_id=%s", (doctor_id,))
    for facility, site in sites.items():
        fee = site.consultationFee
        conn.execute(
            """INSERT INTO doctor_practices (doctor_id,hospital_id,fee_minor_units,currency,public_phone,source_url,checked_at)
               VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() ELSE NULL END)""",
            (doctor_id, facility, fee.minorUnits if fee else None, fee.currency if fee else None, site.phone,
             str(site.sourceUrl), payload.published),
        )
    if payload.published:
        checks = conn.execute(
            """SELECT EXISTS (SELECT 1 FROM doctor_credentials WHERE doctor_id=%s AND verification_status='verified'
               AND verified_at>now()-interval '1 year') AS verified,
               EXISTS (SELECT 1 FROM doctor_practices p JOIN hospitals h ON h.id=p.hospital_id
               WHERE p.doctor_id=%s AND h.is_published) AS practice""", (doctor_id, doctor_id),
        ).fetchone()
        if not (checks["verified"] and checks["practice"] and payload.specialtyCodes):
            raise Problem(409, "publication_review", "Verify registration, specialty and a published practice before publishing.")
    return conn.execute(
        """UPDATE doctors SET display_name=%s,years_experience=%s,experience_as_of=%s,gender=%s,
           languages=%s,profile_source_url=%s,profile_checked_at=now(),is_published=%s,revision=revision+1
           WHERE id=%s RETURNING *""",
        (payload.name.strip(), payload.yearsExperience, payload.experienceAsOf, payload.gender, payload.languages,
         str(payload.profileSourceUrl), payload.published, doctor_id),
    ).fetchone()


@router.get("/admin/doctors")
def list_doctors(svc: Service, member: AdminRead, limit: PAGE_LIMIT = 20, cursor: CURSOR = None):
    decoded = parse_cursor(svc, "admin-doctors", str(member.id), cursor)
    after = UUID(decoded) if decoded else None
    with svc.transaction() as conn:
        rows = conn.execute("SELECT * FROM doctors WHERE (%s::uuid IS NULL OR id>%s) ORDER BY id LIMIT %s",
                            (after, after, limit + 1)).fetchall()
        items = [public_profile(conn, row) for row in rows[:limit]]
        svc.audit(conn, member.id, "list", "doctors")
    cursor = make_cursor(svc, "admin-doctors", str(member.id), str(items[-1]["id"])) if len(rows) > limit else None
    return {"items": items, "nextCursor": cursor}


@router.post("/admin/doctors", status_code=201)
def add_doctor(response: Response, payload: Doctor, svc: Service, member: AdminWrite, key: Idempotency):
    doctor_id = uuid4()
    try:
        with svc.transaction() as conn:
            actual = idempotency(conn, member.id, "doctor", key, svc.digest("doctor", payload.model_dump_json()), doctor_id)
            if actual == doctor_id:
                conn.execute("INSERT INTO doctors (id,display_name) VALUES (%s,%s)", (doctor_id, payload.name))
                row = save_profile(conn, doctor_id, payload)
                svc.audit(conn, member.id, "create", "doctor", doctor_id)
            else:
                row = doctor_row(conn, actual)
            result = public_profile(conn, row)
    except (ForeignKeyViolation, UniqueViolation):
        raise Problem(422, "profile_reference", "Choose a listed facility and approved specialty.") from None
    response.headers["Location"] = f"/api/v1/admin/doctors/{actual}"
    response.headers["ETag"] = etag(row)
    return result


@router.get("/admin/doctors/{doctorId}")
def get_doctor(doctorId: UUID, response: Response, svc: Service, member: AdminRead):
    with svc.transaction() as conn:
        row = doctor_row(conn, doctorId)
        response.headers["ETag"] = etag(row)
        svc.audit(conn, member.id, "read", "doctor", doctorId)
        return public_profile(conn, row)


@router.put("/admin/doctors/{doctorId}")
def put_doctor(doctorId: UUID, response: Response, payload: Doctor, svc: Service, member: AdminWrite, revision: Tag):
    try:
        with svc.transaction() as conn:
            match(doctor_row(conn, doctorId, lock=True), revision)
            row = save_profile(conn, doctorId, payload)
            response.headers["ETag"] = etag(row)
            svc.audit(conn, member.id, "update", "doctor", doctorId)
            return public_profile(conn, row)
    except (ForeignKeyViolation, UniqueViolation):
        raise Problem(422, "profile_reference", "Choose a listed facility and approved specialty.") from None


@router.post("/admin/doctors/{doctorId}/credential-review")
def review_credential(doctorId: UUID, response: Response, payload: CredentialReview, svc: Service, member: AdminWrite, revision: Tag):
    with svc.transaction() as conn:
        match(doctor_row(conn, doctorId, lock=True), revision)
        council, registration = identity(payload.council, payload.registrationNumber)
        changed = conn.execute(
            """UPDATE doctor_credentials SET verification_status=%s,source_url=%s,
               verified_at=CASE WHEN %s='verified' THEN now() ELSE NULL END,reviewed_by=%s
               WHERE doctor_id=%s AND council=%s AND registration_number=%s""",
            (payload.decision, str(payload.evidenceUrl), payload.decision, member.id, doctorId, council, registration),
        ).rowcount
        if not changed:
            raise Problem(404, "credential_missing", "The credential is unavailable.")
        row = conn.execute(
            """UPDATE doctors SET revision=revision+1,is_published=is_published AND
                   EXISTS (SELECT 1 FROM doctor_credentials WHERE doctor_id=%s AND verification_status='verified'
                           AND verified_at>now()-interval '1 year') WHERE id=%s RETURNING *""",
            (doctorId, doctorId),
        ).fetchone()
        response.headers["ETag"] = etag(row)
        svc.audit(conn, member.id, "review_credential", "doctor", doctorId)
        return public_profile(conn, row)


@router.delete("/admin/doctors/{doctorId}", status_code=204)
def unpublish_doctor(doctorId: UUID, svc: Service, member: AdminWrite, revision: Tag):
    with svc.transaction() as conn:
        match(doctor_row(conn, doctorId, lock=True), revision)
        conn.execute("UPDATE doctors SET revision=revision+1,is_published=false WHERE id=%s", (doctorId,))
        svc.audit(conn, member.id, "unpublish", "doctor", doctorId)


@router.get("/admin/facilities")
def list_facilities(svc: Service, member: AdminRead, limit: PAGE_LIMIT = 20, cursor: CURSOR = None,
                    q: Annotated[str | None, Query(min_length=2, max_length=100)] = None):
    binding = svc.digest("admin-facilities", f"{member.id}:{q or ''}").hex()
    decoded = parse_cursor(svc, "admin-facilities", binding, cursor)
    after = UUID(decoded) if decoded else None
    with svc.transaction() as conn:
        rows = conn.execute(
            """SELECT id,display_name AS name,kind,address FROM hospitals WHERE is_published
               AND (%s::text IS NULL OR strpos(lower(display_name),lower(%s))>0)
               AND (%s::uuid IS NULL OR id>%s) ORDER BY id LIMIT %s""", (q, q, after, after, limit + 1),
        ).fetchall()
    page = rows[:limit]
    return {"items": page, "nextCursor": make_cursor(svc, "admin-facilities", binding,
            str(page[-1]["id"])) if len(rows) > limit else None}


@router.get("/admin/analytics")
def analytics(svc: Service, member: AdminRead, start: Annotated[date | None, Query(alias="from")] = None, to: date | None = None):
    to = to or now().date()
    start = start or to - timedelta(days=6)
    if not 0 <= (to - start).days <= 89:
        raise Problem(422, "date_range", "Choose a date range of 90 days or less.")
    with svc.transaction() as conn:
        counts = conn.execute(
            """SELECT (SELECT count(*) FROM searches WHERE created_at >= %s::date
                       AND created_at < %s::date+1) AS "directorySearches",
                      (SELECT count(*) FROM searches WHERE result_count>0 AND created_at >= %s::date
                       AND created_at < %s::date+1) AS "directorySearchesWithMatches",
                      (SELECT count(*) FROM jobs j JOIN reports r ON r.id=j.report_id WHERE j.kind='extract_report'
                       AND j.completed_at >= %s::date AND j.completed_at < %s::date+1
                       AND r.status IN ('needs_review','ready')) AS "reportJobsCompleted",
                      (SELECT count(*) FROM jobs j JOIN reports r ON r.id=j.report_id WHERE j.kind='extract_report'
                       AND j.completed_at >= %s::date AND j.completed_at < %s::date+1
                       AND r.status='failed') AS "reportJobsFailed" """,
            (start, to, start, to, start, to, start, to),
        ).fetchone()
        directory_quality = conn.execute(
            """SELECT count(*) AS "publishedFacilities",
                      count(*) FILTER (WHERE public_phone IS NULL) AS "missingPhone",
                      count(*) FILTER (WHERE address IS NULL OR address='') AS "missingAddress",
                      count(*) FILTER (WHERE checked_at IS NULL OR checked_at < now()-interval '30 days') AS "staleOver30Days",
                      count(*) FILTER (WHERE NOT EXISTS
                        (SELECT 1 FROM facility_specialties fs WHERE fs.hospital_id=h.id)) AS "missingSpecialty",
                      count(*) FILTER (WHERE EXISTS
                        (SELECT 1 FROM facility_specialties fs WHERE fs.hospital_id=h.id AND fs.source='osm')
                        AND NOT EXISTS (SELECT 1 FROM facility_specialties fs
                          WHERE fs.hospital_id=h.id AND fs.source='clinic_partner')) AS "communityOnlySpecialty"
               FROM hospitals h WHERE is_published"""
        ).fetchone()
        duplicate_count = conn.execute(
            """SELECT count(*) AS total FROM hospitals a JOIN hospitals b
               ON a.id<b.id AND a.is_published AND b.is_published
              AND lower(a.display_name)=lower(b.display_name)
              AND ST_DWithin(a.location,b.location,100)"""
        ).fetchone()["total"]
        directory_quality["possibleDuplicates"] = duplicate_count
        svc.audit(conn, member.id, "read", "analytics")
    return {"from": start, "to": to, "counts": counts, "catalogQuality": catalog_quality(),
            "directoryQuality": directory_quality}


@router.get("/admin/directory-issues")
def directory_issues(svc: Service, member: AdminRead):
    with svc.transaction() as conn:
        rows = conn.execute(
            """SELECT f.id,f.comment_ciphertext,f.created_at,
                      COALESCE(r.status,'open') AS status
               FROM feedback f LEFT JOIN directory_issue_reviews r ON r.feedback_id=f.id
               WHERE f.category='directory' ORDER BY f.created_at DESC LIMIT 100"""
        ).fetchall()
        svc.audit(conn, member.id, "read", "directory_issues")
    return {"items": [{"id": row["id"], "comment": svc.decrypt(row["comment_ciphertext"])
             if row["comment_ciphertext"] else "", "status": row["status"],
             "createdAt": row["created_at"]} for row in rows]}


@router.post("/admin/directory-issues/{issue_id}")
def review_directory_issue(issue_id: UUID, decision: IssueDecision, svc: Service, member: AdminWrite):
    with svc.transaction() as conn:
        found = conn.execute("SELECT 1 FROM feedback WHERE id=%s AND category='directory'", (issue_id,)).fetchone()
        if not found:
            raise Problem(404, "issue_missing", "The directory correction is unavailable.")
        conn.execute(
            """INSERT INTO directory_issue_reviews(feedback_id,status,reviewed_by,reviewed_at)
               VALUES (%s,%s,%s,now()) ON CONFLICT (feedback_id) DO UPDATE
               SET status=excluded.status,reviewed_by=excluded.reviewed_by,reviewed_at=excluded.reviewed_at""",
            (issue_id, decision.status, member.id),
        )
        svc.audit(conn, member.id, "review", "directory_issue", issue_id)
    return {"id": issue_id, "status": decision.status}
