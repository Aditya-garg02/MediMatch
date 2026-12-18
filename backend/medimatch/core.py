from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import hmac
import json
from pathlib import Path
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from fastapi import Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT = Path(__file__).resolve().parents[2]
DISCLAIMER = "MediMatch provides decision support. A clinician should confirm the cause."


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MM_", env_file=".env", env_ignore_empty=True, extra="ignore")

    database_url: str
    database_pool_size: int = 10
    signing_key: SecretStr
    encryption_key: SecretStr
    origin: str = "http://localhost:8000"
    synthetic_only: bool = False
    public_demo: bool = False
    secure_cookies: bool = True
    local_storage: Path = Path(".medimatch")
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_sender: str = "MediMatch <auth@example.test>"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    google_places_key: SecretStr | None = None
    browser_maps_key: SecretStr | None = Field(default=None, validation_alias="NEXT_PUBLIC_GOOGLE_MAPS_KEY")
    browser_map_id: str | None = Field(default=None, validation_alias="NEXT_PUBLIC_GOOGLE_MAP_ID")
    openai_key: SecretStr | None = None
    extraction_model: str | None = None
    transcription_model: str | None = None
    tesseract: str = "tesseract"
    pdftoppm: str = "pdftoppm"
    scanner: str | None = None
    clinical_rules_file: Path | None = None

    def verify(self) -> None:
        if self.public_demo and (not self.synthetic_only or self.openai_key or self.google_places_key or self.s3_bucket):
            raise ValueError("Public demo requires synthetic mode and local public directory data without external processing.")
        if len(self.signing_key.get_secret_value()) < 32:
            raise ValueError("MM_SIGNING_KEY must contain at least 32 characters.")
        local_development = self.origin in {"http://localhost:3000", "http://localhost:8000", "http://127.0.0.1:3000"}
        if not self.synthetic_only and not local_development and (
            not self.origin.startswith("https://")
            or not self.secure_cookies
            or not self.scanner
            or not self.s3_bucket
            or not self.smtp_starttls
        ):
            raise ValueError("Real report mode requires HTTPS, secure cookies, private object storage, scanning, and SMTP TLS.")


class Problem(Exception):
    def __init__(self, status: int, code: str, detail: str):
        self.status = status
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Member:
    id: UUID
    session_id: UUID
    role: str
    email: str
    locale: str
    verified_login_at: datetime
    mfa_until: datetime | None

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "locale": self.locale, "role": self.role}


class Services:
    def __init__(self, settings: Settings):
        settings.verify()
        self.settings = settings
        self.key = settings.signing_key.get_secret_value()
        self.cipher = Fernet(settings.encryption_key.get_secret_value().encode("ascii"))
        self.pool = ConnectionPool(
            conninfo=settings.database_url, kwargs={"row_factory": dict_row, "prepare_threshold": None},
            min_size=1, max_size=settings.database_pool_size, timeout=5, open=False,
        )

    @contextmanager
    def transaction(self):
        with self.pool.connection() as connection:
            with connection.transaction():
                yield connection

    def digest(self, scope: str, value: str) -> bytes:
        return hmac.digest(self.key.encode(), f"{scope}:{value}".encode(), sha256)

    def encrypt(self, value: object) -> bytes:
        return self.cipher.encrypt(json.dumps(value, ensure_ascii=False).encode())

    def decrypt(self, value: bytes) -> object:
        return json.loads(self.cipher.decrypt(bytes(value)))

    def rate(self, scope: str, identifier: str, limit: int, window: int = 60) -> None:
        bucket = self.digest(scope, identifier).hex()
        with self.transaction() as conn:
            row = conn.execute(
                """INSERT INTO request_limits (bucket, window_start)
                   VALUES (%s, to_timestamp(floor(extract(epoch FROM now()) / %s) * %s))
                   ON CONFLICT (bucket, window_start) DO UPDATE SET count = request_limits.count + 1
                   RETURNING count""",
                (bucket, window, window),
            ).fetchone()
        if row["count"] > limit:
            raise Problem(429, "rate_limited", "Try again later.")

    def audit(self, conn, actor: UUID | None, action: str, resource: str, identifier: UUID | None = None):
        conn.execute(
            """INSERT INTO audit_events (actor_id, action, resource_type, resource_id, decision, expires_at)
               VALUES (%s, %s, %s, %s, 'allow', now() + interval '90 days')""",
            (actor, action, resource, identifier),
        )


def services(request: Request) -> Services:
    return request.app.state.services


def now() -> datetime:
    return datetime.now(UTC)


def trace_id() -> str:
    return str(uuid4())


def consent(conn, user_id: UUID, purpose: str) -> bool:
    row = conn.execute(
        """SELECT granted, notice_version FROM consent_events WHERE user_id = %s AND purpose = %s
           ORDER BY created_at DESC, id DESC LIMIT 1""",
        (user_id, purpose),
    ).fetchone()
    return bool(row and row["granted"] and row["notice_version"] == "2026-11-21")


def expect_consent(conn, user_id: UUID, purpose: str = "intake_processing") -> None:
    if not consent(conn, user_id, purpose):
        raise Problem(403, "consent_required", "Review the current privacy notice and consent before continuing.")
