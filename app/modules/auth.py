import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Connection, Engine, text

from app.modules import staff_mfa

PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
ACCESS_TTL = timedelta(minutes=10)
SESSION_TTL = timedelta(days=7)
ISSUER = "abh-student-portal"
AUDIENCE = "abh-student-api"
STAFF_AUDIENCE = "abh-staff-api"


class Login(BaseModel):
    institution: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]
    password: str = Field(min_length=1, max_length=256, repr=False)


class StaffLogin(Login):
    factor: str | None = Field(default=None, max_length=64, repr=False)


class Refresh(BaseModel):
    refresh_token: str = Field(min_length=40, max_length=128, repr=False)


class Tokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = int(ACCESS_TTL.total_seconds())


@dataclass(frozen=True)
class Identity:
    institution: UUID
    user_id: UUID
    session_id: UUID
    staff: bool = False
    role_version: int = 0


def unauthorized() -> HTTPException:
    return HTTPException(
        401, "Invalid credentials or session", headers={"WWW-Authenticate": "Bearer"}
    )


def digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def make_tokens(identity: Identity, refresh_secret: str, jwt_secret: str) -> Tokens:
    issued_at = datetime.now(UTC)
    access = make_access(identity, jwt_secret, issued_at)
    return Tokens(access_token=access, refresh_token=f"{identity.session_id}.{refresh_secret}")


def make_access(identity: Identity, jwt_secret: str, issued_at: datetime | None = None) -> str:
    issued_at = issued_at or datetime.now(UTC)
    return jwt.encode({
        "iss": ISSUER,
        "aud": STAFF_AUDIENCE if identity.staff else AUDIENCE,
        "sub": str(identity.user_id),
        "tid": str(identity.institution),
        "sid": str(identity.session_id),
        "iat": issued_at,
        "exp": issued_at + ACCESS_TTL,
        **({"rv": identity.role_version} if identity.staff else {}),
    }, jwt_secret, algorithm="HS256")


def login(engine: Engine, body: Login, peer: str, jwt_secret: str, allow_demo: bool = False, *, staff: bool = False) -> Tokens:
    institution = body.institution.lower()
    identifier = body.identifier.lower()
    rate_keys = [
        hmac.digest(jwt_secret.encode(), f"account:{institution}:{identifier}".encode(), "sha256"),
        hmac.digest(jwt_secret.encode(), f"peer:{peer}".encode(), "sha256"),
    ]
    with engine.begin() as connection:
        # Serialize checks and updates for attempts sharing an account or client address.
        for key in sorted(set(rate_keys)):
            connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {
                "key": int.from_bytes(key[:8], byteorder="big", signed=True),
            })
        for key, limit in zip(rate_keys, (8, 40), strict=True):
            count = connection.execute(text("""
                SELECT count(*) FROM portal.login_failures
                WHERE rate_key = :key AND occurred_at >= clock_timestamp() - interval '15 minutes'
            """), {"key": key}).scalar_one()
            if count >= limit:
                raise HTTPException(429, "Too many login attempts", headers={"Retry-After": "900"})

        lookup = """
            SELECT i.id AS institution_id, u.id AS user_id, u.password_hash
            FROM portal.student_logins AS l
            JOIN portal.institutions AS i ON i.id = l.institution_id
            JOIN portal.memberships AS m ON (m.institution_id, m.user_id) = (l.institution_id, l.user_id)
            JOIN portal.users AS u ON u.id = l.user_id
            WHERE i.slug = :institution AND l.identifier = :identifier
              AND i.active AND m.active AND u.active AND (NOT i.demo_only OR :allow_demo)
        """
        if staff:
            lookup = "SELECT * FROM portal.staff_credentials(:institution, :identifier, :allow_demo)"
        account = connection.execute(text(lookup), {
            "institution": institution, "identifier": identifier, "allow_demo": allow_demo,
        }).mappings().one_or_none()

        try:
            verified = PASSWORDS.verify(account.password_hash if account else DUMMY_HASH, body.password)
        except VerificationError:
            verified = False
        if staff and account is not None and verified:
            staff_mfa.lock_account(connection, account.user_id)
            current = connection.execute(text(lookup), {
                "institution": institution, "identifier": identifier, "allow_demo": allow_demo,
            }).mappings().one_or_none()
            verified = bool(current and current.user_id == account.user_id and
                            current.institution_id == account.institution_id and
                            current.password_hash == account.password_hash) and staff_mfa.verify_login(connection, account.institution_id, account.user_id,
                                             body.factor if isinstance(body, StaffLogin) else None)
        if account is None or not verified:
            connection.execute(
                text("INSERT INTO portal.login_failures (rate_key) VALUES (:key)"),
                [{"key": key} for key in rate_keys],
            )
            if staff:
                connection.execute(text("SELECT portal.record_staff_sign_in_failure(:institution,:allow_demo)"),
                                   {"institution": institution, "allow_demo": allow_demo})
        else:
            refresh_secret = secrets.token_urlsafe(32)
            session_id = connection.execute(text("""
                INSERT INTO portal.sessions (institution_id, user_id, refresh_digest, expires_at, staff)
                VALUES (:institution, :user_id, :digest, :expires_at, :staff) RETURNING id
            """), {
                "institution": account.institution_id,
                "user_id": account.user_id,
                "digest": digest(refresh_secret),
                "staff": staff,
                "expires_at": datetime.now(UTC) + SESSION_TTL,
            }).scalar_one()
            identity = Identity(account.institution_id, account.user_id, session_id, staff)
    if account is None or not verified:
        raise unauthorized()
    return make_tokens(identity, refresh_secret, jwt_secret)


ACTIVE_SESSION = """
    SELECT s.id, s.institution_id, s.user_id, s.refresh_digest, s.staff_binding_id, s.role_version
    FROM portal.sessions AS s
    JOIN portal.memberships AS m ON (m.institution_id, m.user_id) = (s.institution_id, s.user_id)
    JOIN portal.users AS u ON u.id = s.user_id
    JOIN portal.institutions AS i ON i.id = s.institution_id
    WHERE s.id = :session AND s.staff = :staff AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
      AND m.active AND u.active AND i.active AND (NOT i.demo_only OR :allow_demo)
"""


def authenticate(connection: Connection, token: str, jwt_secret: str, allow_demo: bool = False, *, staff: bool = False) -> Identity:
    try:
        claims = jwt.decode(
            token, jwt_secret, algorithms=["HS256"], issuer=ISSUER,
            audience=STAFF_AUDIENCE if staff else AUDIENCE,
            options={"require": ["iss", "aud", "sub", "tid", "sid", "iat", "exp"]},
        )
        if staff and type(claims.get("rv")) is not int:
            raise unauthorized()
        identity = Identity(UUID(claims["tid"]), UUID(claims["sub"]), UUID(claims["sid"]),
                            staff, claims.get("rv", 0))
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        raise unauthorized() from None
    session = connection.execute(
        text(ACTIVE_SESSION), {"session": identity.session_id, "allow_demo": allow_demo, "staff": staff}
    ).mappings().one_or_none()
    if session is None or (session.institution_id, session.user_id) != (identity.institution, identity.user_id):
        raise unauthorized()
    if staff and identity.role_version != session.role_version:
        raise unauthorized()
    return identity


def rotate(engine: Engine, token: str, jwt_secret: str, allow_demo: bool = False, *, staff: bool = False) -> Tokens:
    try:
        raw_id, secret = token.split(".", 1)
        session_id = UUID(raw_id)
    except ValueError:
        raise unauthorized() from None

    presented = digest(secret)
    new_secret = None
    with engine.begin() as connection:
        session = connection.execute(
            text(ACTIVE_SESSION + " FOR UPDATE OF s"), {"session": session_id, "allow_demo": allow_demo, "staff": staff}
        ).mappings().one_or_none()
        if session is None:
            raise unauthorized()
        if hmac.compare_digest(presented, session.refresh_digest):
            new_secret = secrets.token_urlsafe(32)
            connection.execute(text("""
                INSERT INTO portal.used_refresh_tokens (session_id, digest) VALUES (:session, :digest)
            """), {"session": session_id, "digest": presented})
            connection.execute(text("""
                UPDATE portal.sessions SET refresh_digest = :digest WHERE id = :session
            """), {"session": session_id, "digest": digest(new_secret)})
        else:
            seen = connection.execute(text("""
                SELECT 1 FROM portal.used_refresh_tokens WHERE session_id = :session AND digest = :digest
            """), {"session": session_id, "digest": presented}).scalar_one_or_none()
            if seen:
                revoke(connection, session_id)
    if new_secret is None:
        raise unauthorized()
    return make_tokens(Identity(session.institution_id, session.user_id, session.id, staff, session.role_version), new_secret, jwt_secret)


def revoke(connection: Connection, session_id: UUID) -> None:
    connection.execute(text("""
        UPDATE portal.sessions SET revoked_at = clock_timestamp()
        WHERE id = :session AND revoked_at IS NULL
    """), {"session": session_id})
