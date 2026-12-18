"""Report configuration health without printing credentials or provider responses."""

import argparse
from collections.abc import Callable
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import subprocess
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from cryptography.fernet import Fernet
import httpx
import psycopg
from pydantic import ValidationError

from .core import Settings


Status = Literal["SET", "MISSING", "INVALID"]
LOCAL_SMTP = {"mailpit", "localhost", "127.0.0.1", "::1"}
PLACES_URL = "https://places.googleapis.com/v1/places"


def status(value, valid: Callable[[], bool] = lambda: True) -> Status:
    if not value:
        return "MISSING"
    try:
        return "SET" if valid() else "INVALID"
    except Exception:
        return "INVALID"


def email_address(value: str) -> bool:
    return bool(re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", value))


def google_key(value: str) -> bool:
    return bool(re.fullmatch(r"AIza[A-Za-z0-9_-]{35}", value))


def config_status(settings: Settings) -> dict[str, Status]:
    secret = lambda value: value.get_secret_value() if value else ""
    local_smtp = settings.smtp_host in LOCAL_SMTP
    return {
        "PostgreSQL URL": status(settings.database_url, lambda: bool(psycopg.conninfo.conninfo_to_dict(settings.database_url))),
        "Session signing key": status(secret(settings.signing_key), lambda: len(secret(settings.signing_key)) >= 32),
        "Report encryption key": status(secret(settings.encryption_key), lambda: bool(Fernet(secret(settings.encryption_key)))),
        "OpenAI extraction": status(settings.openai_key and settings.extraction_model),
        "OpenAI voice transcription": status(settings.openai_key and settings.transcription_model),
        "Google Places server key": status(settings.google_places_key, lambda: google_key(secret(settings.google_places_key))),
        "Google Maps browser key": status(settings.browser_maps_key, lambda: google_key(secret(settings.browser_maps_key))),
        "Google Maps map ID": status(settings.browser_map_id, lambda: bool(re.fullmatch(r"[A-Za-z0-9_-]{8,80}", settings.browser_map_id))),
        "OpenStreetMap fallback": "SET",
        "SMTP relay": status(settings.smtp_host, lambda: 0 < settings.smtp_port < 65536
                             and email_address(parseaddr(settings.smtp_sender)[1])
                             and (local_smtp or bool(settings.smtp_starttls and settings.smtp_username and settings.smtp_password))),
        "SMTP STARTTLS": "SET" if settings.smtp_starttls else ("MISSING" if local_smtp else "INVALID"),
        "Private object storage": status(settings.s3_bucket, lambda: not settings.s3_endpoint_url
                                         or (urlsplit(settings.s3_endpoint_url).scheme == "https"
                                             and bool(urlsplit(settings.s3_endpoint_url).hostname))),
        "Upload malware scanner": status(settings.scanner, lambda: bool(shutil.which(settings.scanner))),
    }


def postgis(settings: Settings) -> bool:
    with psycopg.connect(settings.database_url, connect_timeout=5, options="-c statement_timeout=5000") as conn:
        return bool(conn.execute("SELECT PostGIS_Version()").fetchone()[0])


def google_places(settings: Settings) -> bool:
    headers = {"X-Goog-Api-Key": settings.google_places_key.get_secret_value()}
    with httpx.Client(timeout=8) as client:
        search = client.post(f"{PLACES_URL}:searchText", headers={**headers, "X-Goog-FieldMask": "places.id"},
                             json={"textQuery": "AIIMS New Delhi hospital", "regionCode": "IN", "pageSize": 1})
        search.raise_for_status()
        place_id = search.json()["places"][0]["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,300}", place_id):
            return False
        details = client.get(f"{PLACES_URL}/{place_id}", headers={**headers, "X-Goog-FieldMask": "id"})
        details.raise_for_status()
        return details.json()["id"] == place_id


def hindi_voice(settings: Settings, sample: Path) -> bool:
    if sample.suffix.lower() != ".wav" or not 44 <= sample.stat().st_size <= 256_000:
        return False
    with sample.open("rb") as clip:
        reply = httpx.post("https://api.openai.com/v1/audio/transcriptions", timeout=20,
                           headers={"Authorization": f"Bearer {settings.openai_key.get_secret_value()}"},
                           files={"file": ("synthetic-hindi.wav", clip, "audio/wav")},
                           data={"model": settings.transcription_model, "language": "hi"})
    reply.raise_for_status()
    return bool(re.search(r"[\u0900-\u097f]", reply.json()["text"]))


def smtp_check(settings: Settings, recipient: str | None, inbox: bool) -> bool:
    if inbox and settings.smtp_host != "mailpit":
        return False
    if recipient and not email_address(recipient):
        return False
    subject = f"MediMatch configuration check {uuid4()}"
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=8) as server:
        if server.ehlo()[0] != 250:
            return False
        if settings.smtp_starttls:
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        if settings.smtp_username and settings.smtp_password:
            server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        if recipient:
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = settings.smtp_sender, recipient, subject
            message.set_content("MediMatch configuration check. This message contains no patient data.")
            if server.send_message(message):
                return False
    if inbox:
        reply = httpx.get("http://mailpit:8025/api/v1/search", params={"query": f'subject:"{subject}"'}, timeout=5)
        reply.raise_for_status()
        return any(message["Subject"] == subject for message in reply.json()["messages"])
    return True


def object_storage(settings: Settings) -> dict[str, Status]:
    store = boto3.client("s3", endpoint_url=settings.s3_endpoint_url,
                         config=Config(connect_timeout=4, read_timeout=5, retries={"total_max_attempts": 1}, signature_version="s3v4"))
    bucket = {"Bucket": settings.s3_bucket}
    store.head_bucket(**bucket)
    r2 = (urlsplit(settings.s3_endpoint_url or "").hostname or "").endswith(".r2.cloudflarestorage.com")

    def public_access_blocked():
        block = store.get_public_access_block(**bucket)["PublicAccessBlockConfiguration"]
        return all(block.get(key) is True for key in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))

    def lifecycle():
        try:
            rules = store.get_bucket_lifecycle_configuration(**bucket)["Rules"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "NoSuchLifecycleConfiguration":
                return False
            raise
        return any(rule.get("Status") == "Enabled" and (rule.get("Expiration") or rule.get("NoncurrentVersionExpiration"))
                   for rule in rules)

    return {
        "Object storage connection": "SET",
        "Private object storage": "MISSING" if r2 else status(True, public_access_blocked),
        "Object storage encryption": "SET" if r2 else status(True, lambda: bool(store.get_bucket_encryption(**bucket)
                                                                                 ["ServerSideEncryptionConfiguration"]["Rules"])),
        "Object storage lifecycle": status(True, lifecycle),
        "Signed object URL generation": status(True, lambda: "X-Amz-Signature=" in store.generate_presigned_url(
            "get_object", Params={**bucket, "Key": uuid4().hex}, ExpiresIn=60)),
    }


def scanner_check(scanner: str) -> bool:
    from .media import scan_file

    with TemporaryDirectory() as directory:
        sample = Path(directory) / "benign.txt"
        sample.write_text("MediMatch synthetic scan check\n", encoding="utf-8")
        scan_file(scanner, sample)
        return True


def live_status(settings: Settings, rows: dict[str, Status], *, local_inbox: bool,
                smtp_test_to: str | None, sample: Path | None) -> dict[str, Status]:
    from .patterns import model_features

    probes = {
        "PostgreSQL URL": lambda: postgis(settings),
        "OpenAI extraction": lambda: "dysuria" in model_features("jalan hoti hai peshab me", settings),
        "Google Places server key": lambda: google_places(settings),
        "SMTP relay": lambda: smtp_check(settings, "medimatch-doctor@example.test" if local_inbox else smtp_test_to, local_inbox),
        "Upload malware scanner": lambda: scanner_check(settings.scanner),
    }
    if sample:
        probes["OpenAI voice transcription"] = lambda: hindi_voice(settings, sample)
    for name, probe in probes.items():
        if rows[name] == "SET":
            rows[name] = status(True, probe)
    if local_inbox or smtp_test_to:
        rows["SMTP test message"] = rows["SMTP relay"]
    if settings.smtp_starttls:
        rows["SMTP STARTTLS"] = rows["SMTP relay"]
    if rows["Private object storage"] == "SET":
        try:
            rows.update(object_storage(settings))
        except Exception:
            rows["Private object storage"] = "INVALID"
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Probe configured services with synthetic data. Provider usage may be billed.")
    mail = parser.add_mutually_exclusive_group()
    mail.add_argument("--local-inbox", action="store_true", help="Send a synthetic check only when configured for the Compose Mailpit host.")
    mail.add_argument("--smtp-test-to", metavar="ADDRESS", help="Send one synthetic message to an operator-authorized inbox.")
    parser.add_argument("--synthetic-hindi-wav", type=Path, help="Optional short, non-patient Hindi WAV used for the voice probe.")
    args = parser.parse_args()
    if (args.smtp_test_to or args.local_inbox or args.synthetic_hindi_wav) and not args.live:
        parser.error("Message and audio probes require --live.")
    try:
        settings = Settings()
    except ValidationError as exc:
        rows = {str(error["loc"][0]): "MISSING" if error["type"] == "missing" else "INVALID"
                for error in exc.errors(include_input=False, include_context=False, include_url=False)}
    else:
        rows = config_status(settings)
        if args.live:
            live_status(settings, rows, local_inbox=args.local_inbox, smtp_test_to=args.smtp_test_to,
                        sample=args.synthetic_hindi_wav)
    for name, value in rows.items():
        print(f"{name:<35} {value}")
    required = ("PostgreSQL URL", "Session signing key", "Report encryption key", "SMTP relay")
    return int("INVALID" in rows.values() or any(rows.get(name) != "SET" for name in required))


if __name__ == "__main__":
    raise SystemExit(main())
