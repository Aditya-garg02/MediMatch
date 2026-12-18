import base64
from datetime import timedelta
from email.message import EmailMessage
import hmac
import secrets
import smtplib
import ssl
import struct
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
import jwt
from pydantic import BaseModel, ConfigDict, Field

from .core import Member, Problem, Services, now, services


router = APIRouter()
ACCESS = "__Host-mm_access"
REFRESH = "__Host-mm_refresh"
CSRF = "__Host-mm_csrf"
JWT_AUDIENCE = "medimatch-web"
Service = Annotated[Services, Depends(services)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestOtp(Input):
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class CheckOtp(Input):
    challengeId: UUID
    code: str = Field(pattern=r"^[0-9]{6}$")


class MfaCode(Input):
    code: str = Field(pattern=r"^[0-9]{6}$")


def check_origin(request: Request, svc: Services) -> None:
    if request.headers.get("origin") != svc.settings.origin:
        raise Problem(403, "origin_invalid", "Use the MediMatch application origin.")


def csrf_ok(request: Request, svc: Services, session_id: UUID) -> bool:
    token = request.headers.get("x-csrf-token", "")
    expected = svc.digest("csrf", str(session_id)).hex()
    return hmac.compare_digest(token.encode(), expected.encode())


def current_member(request: Request, svc: Service) -> Member:
    token = request.cookies.get(ACCESS, "")
    try:
        claims = jwt.decode(token, svc.key, algorithms=["HS256"], audience=JWT_AUDIENCE, issuer="medimatch")
        user_id, session_id = UUID(claims["sub"]), UUID(claims["sid"])
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        raise Problem(401, "session_required", "Sign in to continue.") from None
    with svc.transaction() as conn:
        user = conn.execute(
            """SELECT u.id, u.role, u.email, u.locale, s.verified_login_at, s.mfa_until
               FROM users u JOIN sessions s ON s.user_id = u.id
               WHERE u.id = %s AND s.id = %s AND s.revoked_at IS NULL
                 AND s.expires_at > now() AND u.deletion_requested_at IS NULL""",
            (user_id, session_id),
        ).fetchone()
    if not user:
        raise Problem(401, "session_required", "Sign in to continue.")
    return Member(session_id=session_id, **user)


def member_write(request: Request, svc: Service, member: Annotated[Member, Depends(current_member)]) -> Member:
    check_origin(request, svc)
    if not csrf_ok(request, svc, member.session_id):
        raise Problem(403, "csrf_invalid", "Refresh the application and try again.")
    return member


def require_admin(member: Member) -> Member:
    if member.role != "directory_admin" or not member.mfa_until or member.mfa_until <= now():
        raise Problem(403, "admin_mfa_required", "Administrator verification is required.")
    return member


def admin_read(member: Annotated[Member, Depends(current_member)]) -> Member:
    return require_admin(member)


def admin_write(member: Annotated[Member, Depends(member_write)]) -> Member:
    return require_admin(member)


def principal(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def send_otp(svc: Services, address: str, code: str) -> None:
    cfg = svc.settings
    message = EmailMessage()
    message["From"], message["To"] = cfg.smtp_sender, address
    message["Subject"] = "Your MediMatch sign-in code"
    message.set_content(f"Your MediMatch code is {code}. It expires in 10 minutes.")
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=7) as mail:
        if cfg.smtp_starttls:
            mail.starttls(context=ssl.create_default_context())
        if cfg.smtp_username and cfg.smtp_password:
            mail.login(cfg.smtp_username, cfg.smtp_password.get_secret_value())
        mail.send_message(message)


def issue_session(conn, svc: Services, response: Response, user: dict, previous: dict | None = None) -> None:
    session_id, refresh = uuid4(), secrets.token_urlsafe(48)
    issued = now()
    family_id = previous["family_id"] if previous else uuid4()
    verified = previous["verified_login_at"] if previous else issued
    elevated = previous["mfa_until"] if previous else None
    expires_at = previous["expires_at"] if previous else issued + timedelta(days=7)
    conn.execute(
        """INSERT INTO sessions (id, user_id, refresh_token_digest, expires_at, family_id, verified_login_at, mfa_until)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (session_id, user["id"], svc.digest("refresh", refresh), expires_at, family_id, verified, elevated),
    )
    token = jwt.encode({"sub": str(user["id"]), "sid": str(session_id), "iat": issued,
                        "exp": min(issued + timedelta(minutes=10), expires_at),
                        "aud": JWT_AUDIENCE, "iss": "medimatch"}, svc.key, algorithm="HS256")
    cookie = {"secure": svc.settings.secure_cookies, "samesite": "lax", "path": "/"}
    remaining = max(0, int((expires_at - issued).total_seconds()))
    response.set_cookie(ACCESS, token, httponly=True, max_age=min(remaining, 600), **cookie)
    response.set_cookie(REFRESH, refresh, httponly=True, max_age=remaining, **cookie)
    response.set_cookie(CSRF, svc.digest("csrf", str(session_id)).hex(), max_age=remaining, **cookie)


def clear_session(svc: Services, response: Response) -> None:
    for name in (ACCESS, REFRESH, CSRF):
        response.delete_cookie(name, secure=svc.settings.secure_cookies, httponly=name != CSRF, samesite="lax")


@router.post("/auth/otp/challenges", status_code=202)
def request_otp(payload: RequestOtp, request: Request, svc: Service):
    check_origin(request, svc)
    svc.rate("otp-ip", principal(request), 15, 900)
    email = payload.email.casefold()
    challenge = uuid4()
    try:
        svc.rate("otp-email", email, 3, 900)
    except Problem as exc:
        if exc.code != "rate_limited":
            raise
        return {"challengeId": challenge}
    code = f"{secrets.randbelow(1_000_000):06d}"
    with svc.transaction() as conn:
        conn.execute(
            """INSERT INTO auth_challenges (id,email,code_digest,expires_at,attempts_remaining)
               VALUES (%s,%s,%s,now()+interval '10 minutes',5)""",
            (challenge, email, svc.digest("otp", f"{challenge}:{code}")),
        )
    try:
        send_otp(svc, email, code)
    except (OSError, smtplib.SMTPException) as exc:
        with svc.transaction() as conn:
            conn.execute("DELETE FROM auth_challenges WHERE id = %s", (challenge,))
        if isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError)):
            return {"challengeId": challenge}
        raise Problem(503, "mail_unavailable", "Sign-in email is temporarily unavailable.") from None
    return {"challengeId": challenge}


@router.post("/auth/otp/sessions")
def verify_otp(payload: CheckOtp, request: Request, response: Response, svc: Service):
    check_origin(request, svc)
    svc.rate("otp-verify", principal(request), 40, 900)
    user = None
    with svc.transaction() as conn:
        row = conn.execute(
            """SELECT * FROM auth_challenges WHERE id = %s AND attempts_remaining > 0
               AND expires_at > now() AND consumed_at IS NULL FOR UPDATE""",
            (payload.challengeId,),
        ).fetchone()
        if row:
            expected = svc.digest("otp", f"{payload.challengeId}:{payload.code}")
            if hmac.compare_digest(bytes(row["code_digest"]), expected):
                conn.execute("UPDATE auth_challenges SET consumed_at=now() WHERE id=%s", (payload.challengeId,))
                conn.execute("INSERT INTO users (email) VALUES (%s) ON CONFLICT (email) DO NOTHING", (row["email"],))
                user = conn.execute(
                    "SELECT id,email,locale,role FROM users WHERE email=%s AND deletion_requested_at IS NULL",
                    (row["email"],),
                ).fetchone()
                if user:
                    issue_session(conn, svc, response, user)
            else:
                conn.execute("UPDATE auth_challenges SET attempts_remaining=attempts_remaining-1 WHERE id=%s",
                             (payload.challengeId,))
    if not user:
        raise Problem(401, "invalid_otp", "The code is invalid or expired.")
    return user


def rotate(request: Request, response: Response, svc: Services, logout: bool = False):
    check_origin(request, svc)
    raw = request.cookies.get(REFRESH, "")
    user = None
    with svc.transaction() as conn:
        session = conn.execute(
            "SELECT * FROM sessions WHERE refresh_token_digest=%s AND expires_at>now() FOR UPDATE",
            (svc.digest("refresh", raw),),
        ).fetchone()
        if session:
            if not csrf_ok(request, svc, session["id"]):
                raise Problem(403, "csrf_invalid", "Refresh the application and try again.")
            if session["revoked_at"]:
                conn.execute("UPDATE sessions SET revoked_at=now() WHERE family_id=%s AND revoked_at IS NULL",
                             (session["family_id"],))
            else:
                conn.execute("UPDATE sessions SET revoked_at=now() WHERE id=%s", (session["id"],))
                user = conn.execute("SELECT id,email,locale,role FROM users WHERE id=%s AND deletion_requested_at IS NULL",
                                    (session["user_id"],)).fetchone()
                if user and not logout:
                    issue_session(conn, svc, response, user, session)
    if logout:
        clear_session(svc, response)
        return None
    if not user:
        raise Problem(401, "session_required", "Sign in to continue.")
    return user


@router.post("/auth/sessions/current")
def refresh(request: Request, response: Response, svc: Service):
    svc.rate("refresh", principal(request), 90)
    return rotate(request, response, svc)


@router.delete("/auth/sessions/current", status_code=204)
def logout(request: Request, response: Response, svc: Service):
    rotate(request, response, svc, logout=True)


def totp(secret: bytes, counter: int) -> str:
    digest = hmac.digest(secret, struct.pack(">Q", counter), "sha1")
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


@router.post("/auth/admin/mfa")
def verify_mfa(payload: MfaCode, response: Response, svc: Service, member: Annotated[Member, Depends(member_write)]):
    if member.role != "directory_admin":
        raise Problem(403, "admin_required", "Administrator access is required.")
    svc.rate("admin-mfa", str(member.id), 5, 300)
    with svc.transaction() as conn:
        row = conn.execute("SELECT * FROM admin_totp WHERE user_id=%s FOR UPDATE", (member.id,)).fetchone()
        if not row:
            raise Problem(403, "admin_mfa_required", "Administrator verification is required.")
        secret = base64.b32decode(svc.decrypt(row["secret_ciphertext"]))
        counter = int(now().timestamp()) // 30
        matched = next((step for step in (counter, counter - 1, counter + 1)
                        if step > row["last_counter"] and hmac.compare_digest(totp(secret, step), payload.code)), None)
        if matched is None:
            raise Problem(403, "invalid_mfa", "The verification code is invalid.")
        session = conn.execute("SELECT * FROM sessions WHERE id=%s AND revoked_at IS NULL FOR UPDATE",
                               (member.session_id,)).fetchone()
        if not session:
            raise Problem(401, "session_required", "Sign in to continue.")
        conn.execute("UPDATE admin_totp SET last_counter=%s WHERE user_id=%s", (matched, member.id))
        conn.execute("UPDATE sessions SET revoked_at=now() WHERE id=%s", (member.session_id,))
        session["mfa_until"] = now() + timedelta(minutes=10)
        issue_session(conn, svc, response, member.public(), session)
        svc.audit(conn, member.id, "verify_mfa", "session", member.session_id)
    return member.public()
