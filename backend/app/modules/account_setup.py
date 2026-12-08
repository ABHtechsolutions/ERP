import hmac
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from uuid import UUID, uuid4

from argon2.exceptions import VerificationError
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text

from app.modules.auth import PASSWORDS


class RecoveryRequest(BaseModel):
    institution: str = Field(min_length=1, max_length=64)
    identifier: str = Field(min_length=1, max_length=254)


class RecoveryReset(BaseModel):
    challenge: UUID
    code: str = Field(pattern=r"^[0-9]{6}$", repr=False)
    password: str = Field(min_length=12, max_length=256, repr=False)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256, repr=False)
    password: str = Field(min_length=12, max_length=256, repr=False)


def digest(secret: str, challenge: UUID, code: str) -> bytes:
    return hmac.digest(secret.encode(), f"password-recovery:{challenge}:{code}".encode(), "sha256")


def begin(engine: Engine, request: RecoveryRequest, secret: str, demo: bool, *, staff: bool = False, manual_staging: bool = False) -> UUID:
    if not demo and not manual_staging and not (os.getenv("PORTAL_RECOVERY_SMTP_HOST") and os.getenv("PORTAL_RECOVERY_FROM")):
        raise HTTPException(503, "Password recovery delivery is not configured")
    challenge = uuid4()
    code = f"{secrets.randbelow(1000000):06d}"
    function = "begin_staff_password_recovery" if staff else "begin_password_recovery"
    with engine.begin() as connection:
        destination = connection.scalar(text(f"SELECT portal.{function}(:campus,:login,:id,:digest,:demo)"), {
            "campus": request.institution.strip().lower(), "login": request.identifier.strip().lower(),
            "id": challenge, "digest": digest(secret, challenge, code), "demo": demo,
        })
    if destination:
        try:
            if demo or manual_staging:
                directory = Path(os.environ["PORTAL_STAGING_RECOVERY_DIRECTORY"] if manual_staging else
                                 os.getenv("PORTAL_DEMO_RECOVERY_DIRECTORY", ".demo/recovery"))
                directory.mkdir(mode=0o700, exist_ok=True, parents=True)
                descriptor = os.open(directory / f"{challenge}.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w") as output:
                    output.write(code + "\n")
            else:
                delivery = EmailMessage()
                delivery["From"] = os.environ["PORTAL_RECOVERY_FROM"]
                delivery["To"] = destination
                delivery["Subject"] = "College portal password recovery"
                delivery.set_content(f"Your recovery code is {code}. It expires in 10 minutes.")
                port = int(os.getenv("PORTAL_RECOVERY_SMTP_PORT", "465"))
                with smtplib.SMTP_SSL(os.environ["PORTAL_RECOVERY_SMTP_HOST"], port,
                                      timeout=5, context=ssl.create_default_context()) as server:
                    if os.getenv("PORTAL_RECOVERY_SMTP_USER"):
                        server.login(os.environ["PORTAL_RECOVERY_SMTP_USER"], os.environ["PORTAL_RECOVERY_SMTP_PASSWORD"])
                    server.send_message(delivery)
        except (OSError, ValueError, KeyError):
            # Preserve the same public response for known and unknown identifiers.
            pass
    return challenge


def reset(engine: Engine, body: RecoveryReset, secret: str, *, staff: bool = False) -> None:
    new_hash = PASSWORDS.hash(body.password)
    function = "complete_staff_password_recovery" if staff else "complete_password_recovery"
    with engine.begin() as connection:
        changed = connection.scalar(text(f"SELECT portal.{function}(:id,:digest,:hash)"), {
            "id": body.challenge, "digest": digest(secret, body.challenge, body.code), "hash": new_hash,
        })
    # Commit failed-try counters before replying with an error.
    if not changed:
        raise HTTPException(422, "The recovery code is invalid, expired, or already used")


def needs_setup(connection: Connection, user: UUID) -> bool:
    return bool(connection.scalar(text("SELECT must_change_password FROM portal.users WHERE id = :user"), {"user": user}))


def change(connection: Connection, user: UUID, body: PasswordChange) -> None:
    old_hash = connection.scalar(text("SELECT password_hash FROM portal.users WHERE id = :user"), {"user": user})
    try:
        correct = old_hash and PASSWORDS.verify(old_hash, body.current_password)
    except VerificationError:
        correct = False
    if not correct:
        raise HTTPException(422, "Current password is incorrect")
    if body.current_password == body.password:
        raise HTTPException(422, "Choose a different password")
    if not connection.scalar(text("SELECT portal.change_own_password(:prior,:new)"),
                             {"prior": old_hash, "new": PASSWORDS.hash(body.password)}):
        raise HTTPException(409, "Password changed in another session. Sign in again.")
