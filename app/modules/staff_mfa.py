"""TOTP verification and device replacement for Staff accounts."""

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

SETUP_AUDIENCE = "abh-staff-mfa-setup"


class Enrollment(BaseModel):
    setup_token: str = Field(min_length=30, max_length=1500, repr=False)
    password: str = Field(min_length=1, max_length=256, repr=False)
    new_code: str = Field(pattern=r"^[0-9]{6}$", repr=False)
    current_factor: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$", repr=False)


def key() -> str:
    value = os.getenv("PORTAL_STAFF_MFA_KEY", "")
    if len(value.encode()) < 32:
        raise HTTPException(503, "Staff authenticator service is unavailable")
    return value


def lock_account(connection: Connection, user: UUID) -> None:
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                       {"key": f"password-recovery:{user}"})


def enrolled(connection: Connection, institution: UUID, user: UUID) -> bool:
    return bool(connection.scalar(text("SELECT portal.staff_mfa_enrolled(:campus,:target)"),
                                  {"campus": institution, "target": user}))


def totp_counter(seed: str, code: str, now: float | None = None) -> int | None:
    if not re.fullmatch(r"[0-9]{6}", code):
        return None
    secret = base64.b32decode(seed)
    step = int(time.time() if now is None else now) // 30
    for tick in (step - 1, step, step + 1):
        digest = hmac.digest(secret, tick.to_bytes(8, "big"), "sha1")
        offset = digest[-1] & 15
        expected = (int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff) % 1_000_000
        if hmac.compare_digest(f"{expected:06d}", code):
            return tick
    return None


def recovery_digest(code: str) -> bytes:
    return hashlib.sha256(code.encode()).digest()


def proof(connection: Connection, institution: UUID, user: UUID, factor: str) -> dict:
    if re.fullmatch(r"[0-9a-f]{32}", factor):
        return {"counter": None, "backup": recovery_digest(factor)}
    seed = connection.scalar(text("SELECT portal.staff_mfa_seed(:campus,:target,:key)"),
                             {"campus": institution, "target": user, "key": key()})
    return {"counter": totp_counter(seed, factor) if seed else None, "backup": None}


def verify_login(connection: Connection, institution: UUID, user: UUID, factor: str | None) -> bool:
    if not enrolled(connection, institution, user):
        return True
    if not factor:
        raise HTTPException(428, "Enter the code from your authenticator or a recovery code")
    return bool(connection.scalar(text("SELECT portal.consume_staff_mfa(:campus,:target,:counter,:backup)"),
                                  {"campus": institution, "target": user, **proof(connection, institution, user, factor)}))


def begin_enrollment(identity) -> dict:
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    token = jwt.encode({"aud": SETUP_AUDIENCE, "sub": str(identity.user_id), "sid": str(identity.session_id),
                        "tid": str(identity.institution), "seed": secret,
                        "exp": datetime.now(UTC) + timedelta(minutes=5)}, key(), algorithm="HS256")
    return {"secret": secret, "setup_token": token}


def finish_enrollment(connection: Connection, identity, body: Enrollment, password_hasher) -> list[str]:
    lock_account(connection, identity.user_id)
    try:
        claims = jwt.decode(body.setup_token, key(), algorithms=["HS256"], audience=SETUP_AUDIENCE,
                            options={"require": ["exp", "aud", "sub", "sid", "tid", "seed"]})
        if (claims["sub"], claims["sid"], claims["tid"]) != (
            str(identity.user_id), str(identity.session_id), str(identity.institution)
        ):
            raise ValueError
        counter = totp_counter(claims["seed"], body.new_code)
        password = connection.scalar(text("SELECT portal.staff_mfa_password()"))
        if counter is None or not password or not password_hasher.verify(password, body.password):
            raise ValueError
    except (jwt.InvalidTokenError, ValueError, VerificationError) as error:
        raise HTTPException(422, "Check the setup code and password") from error
    backup = [secrets.token_hex(16) for _ in range(8)]
    prior = (proof(connection, identity.institution, identity.user_id, body.current_factor)
             if body.current_factor else {"counter": None, "backup": None})
    saved = connection.scalar(text("""
        SELECT portal.enroll_staff_mfa(:seed,:key,:counter,:codes,:password,:prior_counter,:prior_backup)
    """), {"seed": claims["seed"], "key": key(), "counter": counter, "password": password,
           "codes": [recovery_digest(code) for code in backup],
           "prior_counter": prior["counter"], "prior_backup": prior["backup"]})
    if not saved:
        raise HTTPException(422, "Check the current authenticator or recovery code")
    return backup
