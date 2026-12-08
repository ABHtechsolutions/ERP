"""Create fictional UI integration accounts in a dedicated developer database."""

import json
import os
import secrets

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from scripts.seed_staff_demo import add_staff
from scripts.seed_students import seed


def main():
    raw_url = os.environ["PORTAL_MIGRATION_DATABASE_URL"]
    url = make_url(raw_url)
    if (
        os.getenv("PORTAL_ENV") != "development"
        or url.drivername != "postgresql+psycopg"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.username != "portal_owner"
        or url.database != "staff_backend_dev"
        or url.query
    ):
        raise SystemExit("Use the dedicated local staff_backend_dev database owned by portal_owner.")
    password = secrets.token_urlsafe(24)
    demo_tag = "ui-integration-" + secrets.token_hex(4)
    engine = create_engine(url)
    try:
        north, _, south, _ = seed(engine, demo_tag, password)
        with engine.begin() as connection:
            for student in (north, south):
                add_staff(connection, student.institution_id, "ui-staff", "Synthetic UI Staff", password,
                          ("professor", "assistant_professor", "mentor", "hod", "management", "admissions",
                           "finance", "exam_cell", "academic_coordinator", "hr", "support", "hostel_transport",
                           "user_admin"))
                add_staff(connection, student.institution_id, "ui-approver", "Synthetic Independent Approver",
                          password, ("management",))
        print(json.dumps({"institutions": [north.institution, south.institution],
                          "staff_id": "ui-staff", "approver_id": "ui-approver", "password": password}, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
