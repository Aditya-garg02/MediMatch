from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Response
import jwt
from pydantic import Field

from .assessments import assessment_row
from .auth import Input, Service, clear_session
from .core import Problem, Services, expect_consent, now
from .intake import WriteMember
from .reports import Idempotency, REPORT_FIELDS, ReadMember, enqueue_delete, idempotency


router = APIRouter()
NOTICE_VERSION = "2026-11-21"
Purpose = Literal["intake_processing", "history", "external_processing"]
PAGE_LIMIT = Annotated[int, Query(ge=1, le=50)]
CURSOR = Annotated[str | None, Query(max_length=2048)]


class ConsentRequest(Input):
    noticeVersion: str
    granted: bool


class Feedback(Input):
    category: Literal["helpful", "incorrect_extraction", "safety", "directory", "other"]
    assessmentId: UUID | None = None
    comment: str | None = Field(default=None, min_length=1, max_length=1000)


def make_cursor(svc: Services, scope: str, owner: str, value: str) -> str:
    return jwt.encode({"sub": owner, "value": value, "aud": scope, "exp": now() + timedelta(minutes=15)},
                      svc.key, algorithm="HS256")


def parse_cursor(svc: Services, scope: str, owner: str, cursor: str | None) -> str | None:
    if not cursor:
        return None
    try:
        claims = jwt.decode(cursor, svc.key, algorithms=["HS256"], audience=scope,
                            options={"require": ["sub", "exp", "value"]})
        if claims["sub"] != owner:
            raise ValueError()
        return claims["value"]
    except (jwt.InvalidTokenError, ValueError):
        raise Problem(422, "cursor_invalid", "Start a new search or history request.") from None


@router.get("/me")
def me(member: ReadMember):
    return member.public()


@router.get("/privacy/notice")
def notice(svc: Service):
    return {
        "version": NOTICE_VERSION, "url": svc.settings.origin + "/api/v1/privacy/notice", "locale": "en-IN",
        "purposes": [
            {"purpose": "intake_processing", "description": "Process submitted health data to return requested results. Process-only records expire within 24 hours."},
            {"purpose": "history", "description": "Save future reports and results until you delete them or withdraw history consent."},
            {"purpose": "external_processing", "description": "Send approved report excerpts or voice recordings to the configured external processor."},
        ],
    }


@router.get("/me/consents")
def get_consents(svc: Service, member: ReadMember):
    with svc.transaction() as conn:
        return conn.execute(
            """SELECT DISTINCT ON (purpose) purpose,notice_version AS "noticeVersion",granted,created_at AS "recordedAt"
               FROM consent_events WHERE user_id=%s ORDER BY purpose,created_at DESC,id DESC""", (member.id,),
        ).fetchall()


def delete_health(conn, user: UUID, saved_only: bool):
    for report in conn.execute(
        """DELETE FROM reports WHERE user_id=%s AND (NOT %s OR save_to_history) RETURNING object_key""",
        (user, saved_only),
    ).fetchall():
        enqueue_delete(conn, report["object_key"])
    conn.execute("DELETE FROM assessments WHERE user_id=%s AND (NOT %s OR save_to_history)", (user, saved_only))


@router.put("/me/consents/{purpose}")
def put_consent(purpose: Purpose, payload: ConsentRequest, svc: Service, member: WriteMember):
    if payload.noticeVersion != NOTICE_VERSION:
        raise Problem(409, "notice_version", "Read the current privacy notice before continuing.")
    with svc.transaction() as conn:
        row = conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (member.id,)).fetchone()
        if not row:
            raise Problem(401, "session_required", "Sign in to continue.")
        update = conn.execute(
            """INSERT INTO consent_events (user_id,purpose,notice_version,granted) VALUES (%s,%s,%s,%s)
               RETURNING purpose,notice_version AS "noticeVersion",granted,created_at AS "recordedAt" """,
            (member.id, purpose, NOTICE_VERSION, payload.granted),
        ).fetchone()
        if not payload.granted and purpose in ("history", "intake_processing"):
            delete_health(conn, member.id, saved_only=purpose == "history")
        svc.audit(conn, member.id, "grant" if payload.granted else "withdraw", "consent")
        return update


@router.delete("/me", status_code=202)
def delete_me(response: Response, svc: Service, member: WriteMember):
    if now() - member.verified_login_at > timedelta(minutes=10):
        raise Problem(403, "recent_login_required", "Sign in again before deleting your account.")
    with svc.transaction() as conn:
        conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (member.id,))
        delete_health(conn, member.id, saved_only=False)
        svc.audit(conn, member.id, "delete", "account")
        conn.execute("DELETE FROM auth_challenges WHERE email=%s", (member.email,))
        conn.execute("DELETE FROM users WHERE id=%s", (member.id,))
    clear_session(svc, response)
    return {"status": "accepted", "requestedAt": now()}


def history_page(svc: Services, member, limit: int, cursor: str | None, kind: str):
    decoded = parse_cursor(svc, kind, str(member.id), cursor)
    try:
        when, row_id = decoded.split("|") if decoded else (None, None)
        before = datetime.fromisoformat(when) if when else None
        identifier = UUID(row_id) if row_id else None
    except (ValueError, AttributeError):
        raise Problem(422, "cursor_invalid", "Start a new history request.") from None
    fields = REPORT_FIELDS if kind == "reports" else 'id, created_at AS "createdAt", public_result_ciphertext'
    with svc.transaction() as conn:
        expect_consent(conn, member.id, "history")
        rows = conn.execute(
            f"""SELECT {fields} FROM {kind} WHERE user_id=%s AND save_to_history
                AND (%s::timestamptz IS NULL OR (created_at,id)<(%s,%s))
                ORDER BY created_at DESC,id DESC LIMIT %s""",
            (member.id, before, before, identifier, limit + 1),
        ).fetchall()
        svc.audit(conn, member.id, "list", kind)
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    next_cursor = make_cursor(svc, kind, str(member.id),
                              f"{last['createdAt'].isoformat()}|{last['id']}") if last else None
    return {"items": page if kind == "reports" else [svc.decrypt(row["public_result_ciphertext"]) for row in page],
            "nextCursor": next_cursor}


@router.get("/reports")
def list_reports(svc: Service, member: ReadMember, limit: PAGE_LIMIT = 20, cursor: CURSOR = None):
    return history_page(svc, member, limit, cursor, "reports")


@router.get("/assessments")
def list_assessments(svc: Service, member: ReadMember, limit: PAGE_LIMIT = 20, cursor: CURSOR = None):
    return history_page(svc, member, limit, cursor, "assessments")


@router.get("/me/trends")
def trends(svc: Service, member: ReadMember, testCode: Annotated[str | None, Query(max_length=160)] = None,
           since: Annotated[date | None, Query(alias="from")] = None, to: date | None = None):
    if since and to and since > to:
        raise Problem(422, "date_range", "The end date must follow the start date.")
    with svc.transaction() as conn:
        expect_consent(conn, member.id, "history")
        rows = conn.execute(
            """SELECT e.test_code,e.specimen_code,e.canonical_unit,e.canonical_value::text AS value,
                      coalesce(e.observed_on,r.collected_on) AS observed,e.id,r.id AS report_id
               FROM extracted_values e JOIN reports r ON r.id=e.report_id
               WHERE r.user_id=%s AND r.save_to_history AND r.status='ready'
               AND e.confirmation IN ('confirmed','corrected') AND e.value_relation='='
               AND e.canonical_value IS NOT NULL AND e.test_code IS NOT NULL
               AND coalesce(e.observed_on,r.collected_on) BETWEEN
                   coalesce(%s::date,'-infinity'::date) AND coalesce(%s::date,'infinity'::date)
               AND (%s::text IS NULL OR e.test_code=%s) ORDER BY observed,e.id LIMIT 5000""",
            (member.id, since, to, testCode, testCode),
        ).fetchall()
        svc.audit(conn, member.id, "read", "trends")
    series = {}
    for row in rows:
        key = (row["test_code"], row["specimen_code"], row["canonical_unit"])
        item = series.setdefault(key, {"testCode": key[0], "specimenCode": key[1], "unit": key[2], "points": []})
        item["points"].append({"date": row["observed"], "value": row["value"],
                               "reportId": row["report_id"], "observationId": row["id"]})
    return {"series": list(series.values())}


@router.post("/feedback", status_code=201)
def feedback(payload: Feedback, svc: Service, member: WriteMember, key: Idempotency):
    svc.rate("feedback", str(member.id), 20, 900)
    fingerprint = svc.digest("feedback", payload.model_dump_json())
    identifier = uuid4()
    with svc.transaction() as conn:
        if payload.assessmentId:
            assessment_row(conn, member.id, payload.assessmentId)
        result = idempotency(conn, member.id, "feedback", key, fingerprint, identifier)
        if result == identifier:
            conn.execute(
                "INSERT INTO feedback (id,user_id,assessment_id,category,comment_ciphertext) VALUES (%s,%s,%s,%s,%s)",
                (identifier, member.id, payload.assessmentId, payload.category,
                 svc.encrypt(payload.comment) if payload.comment else None),
            )
    return {"id": result}
