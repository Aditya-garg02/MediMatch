import logging
import time
from uuid import uuid4

from .core import Services, Settings, consent
from .intake import text_safety
from .media import MediaFailure, extract_pages, lab_rows, model_lab_rows
from .reports import enqueue_delete, insert_observation
from .storage import ObjectStore


log = logging.getLogger("medimatch.worker")


def expire(svc: Services) -> None:
    with svc.transaction() as conn:
        removed = conn.execute(
            """DELETE FROM reports WHERE id IN
               (SELECT id FROM reports WHERE expires_at<=now() LIMIT 100 FOR UPDATE SKIP LOCKED)
               RETURNING object_key""",
        ).fetchall()
        for row in removed:
            enqueue_delete(conn, row["object_key"])
        for table, predicate in (
            ("assessments", "expires_at<=now()"), ("searches", "expires_at<=now()"),
            ("auth_challenges", "expires_at<=now()"), ("sessions", "expires_at<=now()"),
            ("request_limits", "window_start<=now()-interval '1 day'"),
            ("idempotency_records", "expires_at<=now()"), ("audit_events", "expires_at<=now()"),
            ("jobs", "completed_at<=now()-interval '7 days'"),
        ):
            conn.execute(f"DELETE FROM {table} WHERE {predicate}")


def claim(svc: Services):
    with svc.transaction() as conn:
        job = conn.execute(
            """UPDATE jobs SET attempts=attempts+1,lease_until=now()+interval '30 minutes',lease_token=%s
               WHERE id=(SELECT id FROM jobs WHERE completed_at IS NULL AND run_after<=now()
               AND (lease_until IS NULL OR lease_until<=now()) ORDER BY run_after,id
               FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""", (uuid4(),),
        ).fetchone()
        return job


def complete(conn, job: dict) -> None:
    conn.execute("""UPDATE jobs SET completed_at=now(),lease_until=NULL,lease_token=NULL,
                    object_key=CASE WHEN kind='purge_object' THEN 'purged' ELSE object_key END
                    WHERE id=%s AND lease_token=%s""", (job["id"], job["lease_token"]))


def process(svc: Services, store: ObjectStore, job: dict) -> None:
    if job["kind"] == "purge_object":
        store.delete(job["object_key"])
        with svc.transaction() as conn:
            complete(conn, job)
        return
    with svc.transaction() as conn:
        report = conn.execute(
            """UPDATE reports SET status='processing' WHERE id=%s
               AND (expires_at IS NULL OR expires_at>now()) RETURNING *""", (job["report_id"],),
        ).fetchone()
        if not report:
            return
        external = consent(conn, report["user_id"], "external_processing")
    pages = extract_pages(svc.settings, report["media_type"], store.get(report["object_key"]))
    findings = []
    remaining = 500
    for index, page in enumerate(pages, 1):
        rows = lab_rows(page)
        if external and rows:
            with svc.transaction() as conn:
                still_allowed = consent(conn, report["user_id"], "external_processing")
            if still_allowed:
                parsed = model_lab_rows(svc.settings, page)
                # Preserve locally sourced findings if the external parser abstains or fails.
                if parsed and set(row.source for row in rows) == set(row.source for row in parsed):
                    rows = parsed
        findings.extend((index, row) for row in rows[:remaining])
        remaining -= min(remaining, len(rows))
    needs_safety_review = any(text_safety(page).outcome != "continue" for page in pages)
    demo = svc.settings.synthetic_only and any("synthetic laboratory report" in page.casefold() for page in pages)
    with svc.transaction() as conn:
        report_lock = conn.execute(
            "SELECT id FROM reports WHERE id=%s AND (expires_at IS NULL OR expires_at>now()) FOR UPDATE",
            (job["report_id"],),
        ).fetchone()
        active = conn.execute("SELECT 1 FROM jobs WHERE id=%s AND lease_token=%s FOR UPDATE",
                              (job["id"], job["lease_token"])).fetchone()
        if not report_lock or not active:
            return
        conn.execute("DELETE FROM extracted_values WHERE report_id=%s", (job["report_id"],))
        for page_number, row in findings:
            insert_observation(conn, job["report_id"], page_number, row)
        conn.execute("""UPDATE reports SET status='needs_review',revision=revision+1,safety_review_required=%s,
                        synthetic_fixture=%s WHERE id=%s""", (needs_safety_review, demo, job["report_id"]))
        complete(conn, job)


def failed(svc: Services, job: dict, code: str) -> None:
    with svc.transaction() as conn:
        if job["report_id"]:
            conn.execute("SELECT id FROM reports WHERE id=%s FOR UPDATE", (job["report_id"],))
        active = conn.execute("SELECT 1 FROM jobs WHERE id=%s AND lease_token=%s FOR UPDATE",
                              (job["id"], job["lease_token"])).fetchone()
        if not active:
            return
        terminal = bool(job["report_id"] and (job["attempts"] >= 3 or code != "processing_unavailable"))
        if terminal:
            conn.execute("UPDATE reports SET status='failed',failure_code=%s WHERE id=%s", (code, job["report_id"]))
            complete(conn, job)
        else:
            delay = min(2 ** min(12, job["attempts"]), 3600)
            conn.execute("""UPDATE jobs SET lease_until=NULL,lease_token=NULL,run_after=now()+%s*interval '1 second'
                            WHERE id=%s""", (delay, job["id"]))


def tick(svc: Services, store: ObjectStore) -> bool:
    job = claim(svc)
    if not job:
        return False
    try:
        process(svc, store, job)
    except MediaFailure as exc:
        failed(svc, job, exc.code)
    except Exception:
        log.error("Job processing failed: kind=%s id=%s", job["kind"], job["id"])
        failed(svc, job, "processing_unavailable")
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    svc = Services(Settings())
    store = ObjectStore(svc)
    with svc.pool:
        due = 0.0
        while True:
            try:
                if time.monotonic() >= due:
                    expire(svc)
                    due = time.monotonic() + 60
                if not tick(svc, store):
                    time.sleep(2)
            except Exception:
                log.error("Worker cycle failed. Retrying.")
                time.sleep(5)


if __name__ == "__main__":
    main()
