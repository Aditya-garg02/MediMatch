from datetime import date
from decimal import Decimal
from hashlib import sha256
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from pydantic import Field

from .auth import Input, Service, current_member
from .core import Member, Problem, Services, consent, expect_consent
from .intake import WriteMember, require_receipt
from .media import DOCUMENT_LIMIT, LabCandidate, check_signature
from .storage import ObjectStore


router = APIRouter()
ReadMember = Annotated[Member, Depends(current_member)]
Idempotency = Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128,
                                    pattern=r"^[A-Za-z0-9_.:-]+$")]
ReportKind = Literal["lab_report", "prescription", "discharge_summary", "other"]
REPORT_FIELDS = """id, kind, media_type AS "mediaType", status, revision, created_at AS "createdAt",
                    collected_on AS "collectedOn", expires_at AS "expiresAt", failure_code AS "failureCode" """
OBS_FIELDS = """id, test_name AS "testName", test_code AS "testCode", specimen_code AS "specimenCode",
                 raw_value AS "rawValue", numeric_value::text AS "numericValue", value_relation AS relation,
                 raw_unit AS "rawUnit", reference_text AS "referenceText", reference_low::text AS "referenceLow",
                 reference_high::text AS "referenceHigh", raw_abnormal_flag AS "rawAbnormalFlag",
                 abnormal_flag AS "abnormalFlag", source_page AS "sourcePage", observed_on AS "observedOn", confirmation"""
NUMBER = r"-?[0-9]+(?:\.[0-9]+)?"
VALUE = re.compile(rf"\s*(<=|>=|<|>|=)?\s*({NUMBER})\s*")
REFERENCE = re.compile(rf"\s*({NUMBER})\s*(?:-|–|to)\s*({NUMBER})\s*", re.I)
MEASUREMENTS = {"hba1c": ("hba1c", "%"), "hemoglobin a1c": ("hba1c", "%"),
                "creatinine": ("creatinine", "mg/dL"), "serum creatinine": ("creatinine", "mg/dL"),
                "sgpt": ("alt", "U/L"), "alt": ("alt", "U/L"), "alt (sgpt)": ("alt", "U/L"),
                "hemoglobin": ("hemoglobin", "g/dL"), "haemoglobin": ("hemoglobin", "g/dL"),
                "hb": ("hemoglobin", "g/dL"), "tsh": ("tsh", "mIU/L"),
                "total cholesterol": ("total_cholesterol", "mg/dL"),
                "ldl cholesterol": ("ldl_cholesterol", "mg/dL"),
                "hdl cholesterol": ("hdl_cholesterol", "mg/dL")}


class Values(Input):
    testName: str = Field(min_length=1, max_length=160)
    rawValue: str = Field(min_length=1, max_length=160)
    rawUnit: str | None = Field(max_length=160)
    referenceText: str | None = Field(max_length=1000)
    rawAbnormalFlag: str | None = Field(max_length=160)
    observedOn: date | None


class Confirm(Input):
    id: UUID
    action: Literal["confirm", "reject"]


class Correct(Input):
    id: UUID
    action: Literal["correct"]
    values: Values


class Review(Input):
    revision: int = Field(ge=1)
    items: list[Annotated[Confirm | Correct, Field(discriminator="action")]] = Field(max_length=500)


def owned_report(conn, user: UUID, report: UUID, lock: bool = False):
    statement = f"SELECT {REPORT_FIELDS}, object_key FROM reports WHERE id=%s AND user_id=%s AND (expires_at IS NULL OR expires_at>now())"
    row = conn.execute(statement + (" FOR UPDATE" if lock else ""), (report, user)).fetchone()
    if not row:
        raise Problem(404, "report_missing", "The report is unavailable.")
    return row


def report_public(row: dict) -> dict:
    return {key: value for key, value in row.items() if key != "object_key"}


def idempotency(conn, user: UUID, operation: str, key: str, digest: bytes, resource: UUID) -> UUID:
    conn.execute(
        """DELETE FROM idempotency_records WHERE user_id=%s AND operation=%s AND request_key=%s AND expires_at<=now()""",
        (user, operation, key),
    )
    row = conn.execute(
        """INSERT INTO idempotency_records (user_id, operation, request_key, request_digest, resource_id, expires_at)
           VALUES (%s,%s,%s,%s,%s,now()+interval '24 hours')
           ON CONFLICT (user_id,operation,request_key) DO UPDATE SET request_key=excluded.request_key
           RETURNING resource_id,request_digest""",
        (user, operation, key, digest, resource),
    ).fetchone()
    if bytes(row["request_digest"]) != digest:
        raise Problem(409, "idempotency_conflict", "Use a new idempotency key for a different request.")
    return row["resource_id"]


def enqueue_delete(conn, key: str) -> None:
    conn.execute(
        """INSERT INTO jobs (kind,dedupe_key,object_key) VALUES ('purge_object',%s,%s)
           ON CONFLICT (dedupe_key) DO NOTHING""", ("purge:" + key, key),
    )


def normalized(name: str, raw_value: str, unit: str | None, reference: str | None, raw_flag: str | None):
    match = VALUE.fullmatch(raw_value) if len(raw_value) <= 40 else None
    number = Decimal(match[2]) if match else None
    relation = (match[1] or "=") if match else None
    limits = REFERENCE.fullmatch(reference or "") if len(reference or "") <= 80 else None
    low, high = (Decimal(limits[1]), Decimal(limits[2])) if limits else (None, None)
    if low is not None and low > high:
        low, high = None, None
    flag = {"h": "high", "high": "high", "l": "low", "low": "low", "normal": "normal",
            "critical": "critical", "abnormal": "abnormal"}.get((raw_flag or "").casefold().strip(), "unknown")
    if flag == "unknown" and number is not None and relation == "=" and low is not None and high is not None:
        flag = "low" if number < low else "high" if number > high else "normal"
    code, canonical_unit = MEASUREMENTS.get(name.casefold().strip(), (None, None))
    if relation != "=" or not unit or not canonical_unit or unit.strip().casefold() != canonical_unit.casefold():
        return code, number, relation, None, None, low, high, flag
    return code, number, relation, number, canonical_unit, low, high, flag


def insert_observation(conn, report_id: UUID, page: int, row: LabCandidate):
    code, value, relation, normalized_value, normalized_unit, low, high, flag = normalized(
        row.name, row.value, row.unit, row.reference, row.flag)
    conn.execute(
        """INSERT INTO extracted_values
           (report_id,test_name,test_code,raw_value,numeric_value,value_relation,raw_unit,
            canonical_value,canonical_unit,reference_text,reference_low,reference_high,raw_abnormal_flag,
            abnormal_flag,source_page,parser_version)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'lab-lines-v1')""",
        (report_id, row.name, code, row.value, value, relation, row.unit, normalized_value, normalized_unit,
         row.reference, low, high, row.flag, flag, page),
    )


@router.post("/reports", status_code=202)
def upload(
    request: Request, response: Response, svc: Service, member: WriteMember, key: Idempotency,
    file: Annotated[UploadFile, File()], kind: Annotated[ReportKind, Form()],
    screenToken: Annotated[str, Form(min_length=20, max_length=2048)],
):
    require_receipt(svc, member, screenToken)
    svc.rate("upload", str(member.id), 20, 900)
    data = file.file.read(DOCUMENT_LIMIT + 1)
    if len(data) > DOCUMENT_LIMIT:
        raise Problem(413, "report_size", "The report exceeds 15 MiB.")
    mime = file.content_type or ""
    check_signature(mime, data)
    document = uuid4()
    fingerprint = sha256(f"{kind}:{mime}:".encode() + data).digest()
    stored = False
    store: ObjectStore = request.app.state.store
    try:
        with svc.transaction() as conn:
            conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (member.id,))
            expect_consent(conn, member.id)
            report = idempotency(conn, member.id, "upload", key, fingerprint, document)
            if report == document:
                save = consent(conn, member.id, "history")
                conn.execute(
                    """INSERT INTO reports (id,user_id,kind,object_key,media_type,status,expires_at,save_to_history)
                       VALUES (%s,%s,%s,%s,%s,'quarantined',CASE WHEN %s THEN NULL ELSE now()+interval '24 hours' END,%s)""",
                    (report, member.id, kind, str(report), mime, save, save),
                )
                store.put(str(report), data)
                stored = True
                conn.execute("INSERT INTO jobs (kind,dedupe_key,report_id) VALUES ('extract_report',%s,%s)",
                             ("extract:" + str(report), report))
                svc.audit(conn, member.id, "upload", "report", report)
            row = owned_report(conn, member.id, report)
    except Exception:
        if stored:
            # Resolve uncertain commit before triggering cleanup. The storage lifecycle is the last backstop.
            try:
                with svc.transaction() as conn:
                    exists = conn.execute("SELECT 1 FROM reports WHERE id=%s", (document,)).fetchone()
                    if not exists:
                        enqueue_delete(conn, str(document))
            except Exception:
                pass
        raise
    response.headers["Location"] = f"/api/v1/reports/{report}"
    response.headers["Retry-After"] = "2"
    return report_public(row)


@router.get("/reports/{reportId}")
def get_report(reportId: UUID, response: Response, svc: Service, member: ReadMember):
    with svc.transaction() as conn:
        row = owned_report(conn, member.id, reportId)
        svc.audit(conn, member.id, "read", "report", reportId)
    if row["status"] in ("quarantined", "processing"):
        response.headers["Retry-After"] = "2"
    return report_public(row)


@router.delete("/reports/{reportId}", status_code=204)
def delete_report(reportId: UUID, svc: Service, member: WriteMember):
    with svc.transaction() as conn:
        row = conn.execute("DELETE FROM reports WHERE id=%s AND user_id=%s RETURNING object_key",
                           (reportId, member.id)).fetchone()
        if row:
            enqueue_delete(conn, row["object_key"])
            svc.audit(conn, member.id, "delete", "report", reportId)


@router.get("/reports/{reportId}/original")
def original(reportId: UUID, request: Request, svc: Service, member: ReadMember):
    with svc.transaction() as conn:
        row = owned_report(conn, member.id, reportId, lock=True)
        if row["status"] not in ("ready", "needs_review"):
            raise Problem(409, "report_not_ready", "The original report is unavailable at this stage.")
        data = request.app.state.store.get(row["object_key"])
        svc.audit(conn, member.id, "download", "report", reportId)
    extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[row["mediaType"]]
    return Response(data, media_type=row["mediaType"],
                    headers={"Content-Disposition": f'attachment; filename="report.{extension}"'})


@router.get("/reports/{reportId}/observations")
def observations(reportId: UUID, svc: Service, member: ReadMember):
    with svc.transaction() as conn:
        row = owned_report(conn, member.id, reportId)
        if row["status"] not in ("needs_review", "ready"):
            raise Problem(409, "observations_unavailable", "The report is not ready for review.")
        items = conn.execute(f"SELECT {OBS_FIELDS} FROM extracted_values WHERE report_id=%s ORDER BY source_page,id",
                             (reportId,)).fetchall()
        svc.audit(conn, member.id, "read", "observations", reportId)
    return {"revision": row["revision"], "items": items}


@router.put("/reports/{reportId}/observations")
def review(reportId: UUID, payload: Review, svc: Service, member: WriteMember):
    with svc.transaction() as conn:
        row = owned_report(conn, member.id, reportId, lock=True)
        if row["status"] not in ("ready", "needs_review") or row["revision"] != payload.revision:
            raise Problem(409, "report_revision", "Reload the report before reviewing observations.")
        existing = conn.execute("SELECT id,confirmation FROM extracted_values WHERE report_id=%s", (reportId,)).fetchall()
        all_ids = {item["id"] for item in existing}
        unreviewed = {item["id"] for item in existing if item["confirmation"] == "unreviewed"}
        ids = {item.id for item in payload.items}
        if len(ids) != len(payload.items) or not unreviewed <= ids <= all_ids:
            raise Problem(422, "observation_review", "Review every unreviewed observation once.")
        for item in payload.items:
            if isinstance(item, Correct):
                v = item.values
                code, num, relation, cn, unit, low, high, flag = normalized(
                    v.testName, v.rawValue, v.rawUnit, v.referenceText, v.rawAbnormalFlag)
                conn.execute(
                    """UPDATE extracted_values SET test_name=%s,test_code=%s,raw_value=%s,numeric_value=%s,
                       value_relation=%s,raw_unit=%s,canonical_value=%s,canonical_unit=%s,reference_text=%s,
                       reference_low=%s,reference_high=%s,raw_abnormal_flag=%s,abnormal_flag=%s,
                       observed_on=%s,confirmation='corrected' WHERE id=%s""",
                    (v.testName, code, v.rawValue, num, relation, v.rawUnit, cn, unit, v.referenceText,
                     low, high, v.rawAbnormalFlag, flag, v.observedOn, item.id),
                )
            else:
                conn.execute("UPDATE extracted_values SET confirmation=%s WHERE id=%s",
                             ("confirmed" if item.action == "confirm" else "rejected", item.id))
        svc.audit(conn, member.id, "review", "observations", reportId)
        return conn.execute(
            f"UPDATE reports SET status='ready',revision=revision+1 WHERE id=%s RETURNING {REPORT_FIELDS}",
            (reportId,),
        ).fetchone()
