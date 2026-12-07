"""Seed fictional Student and Staff login accounts in the private Staff demo database."""

import os
import secrets
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.modules.auth import PASSWORDS
from scripts.seed_students import seed


def main():
    url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
    socket = Path(url.query.get("host", "")).resolve()
    if (url.drivername != "postgresql+psycopg" or url.database != "staff_portal_demo"
            or url.host is not None or socket.parent != Path("/private/tmp")
            or not socket.name.startswith("abh-staff-demo-") or socket.stat().st_mode & 0o077):
        raise SystemExit("Use the private Staff demo PostgreSQL socket and staff_portal_demo database.")
    engine = create_engine(url)
    student_password = secrets.token_urlsafe(18)
    staff_password = secrets.token_urlsafe(18)
    student = seed(engine, "staff-demo-" + secrets.token_hex(3), student_password)[0]
    with engine.begin() as connection:
        user = connection.execute(text("""
            INSERT INTO portal.users (password_hash) VALUES (:hash) RETURNING id
        """), {"hash": PASSWORDS.hash(staff_password)}).scalar_one()
        params = {"campus": student.institution_id, "user": user}
        connection.execute(text("""
            INSERT INTO portal.memberships (institution_id, user_id) VALUES (:campus, :user)
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_profiles (institution_id, user_id, full_name)
            VALUES (:campus, :user, 'Morgan Demo')
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_logins (institution_id, user_id, identifier)
            VALUES (:campus, :user, 'staff-demo'), (:campus, :user, 'morgan@example.test')
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_role_bindings (institution_id, user_id, role)
            VALUES (:campus, :user, :role)
        """), [{**params, "role": role} for role in (
            "professor", "assistant_professor", "mentor", "hod", "management", "admissions",
            "finance", "exam_cell", "academic_coordinator", "hr", "support", "hostel_transport", "user_admin",
        )])
        connection.execute(text("""
            INSERT INTO portal.staff_mentee_scope (institution_id, user_id, binding_id, student_user_id)
            SELECT institution_id, user_id, id, :mentee FROM portal.staff_role_bindings
            WHERE institution_id = :campus AND user_id = :user AND role = 'mentor'
        """), {**params, "mentee": student.user_id})
    engine.dispose()
    print(f"Institution: {student.institution}")
    print(f"Student ID: {student.roll}")
    print(f"Student password: {student_password}")
    print("Staff ID: staff-demo")
    print(f"Staff password: {staff_password}")


if __name__ == "__main__":
    main()
