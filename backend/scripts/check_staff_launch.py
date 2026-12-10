"""Validate launch settings locally without contacting providers or databases."""

import argparse
import os

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


from app.core import portal_mail


def check(settings, mail: tuple[str, ...]) -> list[str]:
    errors = []
    if settings.get("PORTAL_LIMITED_STAFF_LAUNCH") != "1":
        errors.append("Set PORTAL_LIMITED_STAFF_LAUNCH=1.")
    if settings.get("PORTAL_DEMO_ENABLED") == "1":
        errors.append("Disable PORTAL_DEMO_ENABLED.")
    for name in ("PORTAL_JWT_SECRET", "PORTAL_STAFF_MFA_KEY"):
        if len(settings.get(name, "").encode()) < 32:
            errors.append(f"Set {name} to a secret of at least 32 bytes.")
    if settings.get("PORTAL_JWT_SECRET") and settings.get("PORTAL_JWT_SECRET") == settings.get("PORTAL_STAFF_MFA_KEY"):
        errors.append("Use distinct JWT and MFA secrets.")
    try:
        database = make_url(settings.get("PORTAL_DATABASE_URL", ""))
        valid_database = database.drivername == "postgresql+psycopg" and database.username == "portal_app"
    except (ArgumentError, ValueError):
        valid_database = False
    if not valid_database:
        errors.append("Set PORTAL_DATABASE_URL to a PostgreSQL portal_app connection URL.")
    for channel in mail:
        try:
            portal_mail.settings_for(channel, settings)
        except ValueError as error:
            errors.append(str(error))
    if "STAFF_INVITATION" in mail and not portal_mail.valid_https_url(
        settings.get("PORTAL_STAFF_INVITATION_SETUP_URL", "")
    ):
        errors.append("Set PORTAL_STAFF_INVITATION_SETUP_URL to the HTTPS account setup page.")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mail", action="append", default=[],
                        choices=("RECOVERY", "STAFF_INVITATION", "ADMISSIONS", "GUARDIAN", "FEE_REMINDER"))
    args = parser.parse_args()
    errors = check(os.environ, tuple(args.mail))
    for error in errors:
        print(error)
    if errors:
        return 1
    print("Configuration checks passed. Provider connectivity and staging verification are separate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
