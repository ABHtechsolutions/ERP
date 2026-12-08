"""Seed fictional Student and Staff login accounts in the private Staff demo database."""

import os
import secrets
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.modules.auth import PASSWORDS
from scripts.seed_demo import seed


def add_staff(connection, institution, identifier, name, password, roles):
    user = connection.scalar(text("""
        INSERT INTO portal.users (password_hash) VALUES (:hash) RETURNING id
    """), {"hash": PASSWORDS.hash(password)})
    params = {"campus": institution, "user": user, "identifier": identifier, "name": name}
    connection.execute(text("""
        INSERT INTO portal.memberships (institution_id,user_id) VALUES (:campus,:user)
    """), params)
    connection.execute(text("""
        INSERT INTO portal.staff_profiles (institution_id,user_id,full_name) VALUES (:campus,:user,:name)
    """), params)
    connection.execute(text("""
        INSERT INTO portal.staff_logins (institution_id,user_id,identifier)
        VALUES (:campus,:user,:identifier), (:campus,:user,:identifier || '@example.test')
    """), params)
    connection.execute(text("""
        INSERT INTO portal.staff_role_bindings (institution_id,user_id,role) VALUES (:campus,:user,:role)
    """), [{**params, "role": role} for role in roles])
    return user


def main():
    url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
    socket = Path(url.query.get("host", "")).resolve()
    if (url.drivername != "postgresql+psycopg" or url.database != "staff_portal_demo"
            or url.host is not None or socket.parent != Path("/private/tmp")
            or not socket.name.startswith("abh-staff-demo-") or socket.stat().st_mode & 0o077):
        raise SystemExit("Use the private Staff demo PostgreSQL socket and staff_portal_demo database.")
    engine = create_engine(url)
    student_password, staff_password, manager_password, employee_password = (
        secrets.token_urlsafe(18) for _ in range(4)
    )
    campus = "staff-demo-" + secrets.token_hex(3)
    seed(engine, student_password, ((campus, "Staff Demo College", ("Learner Demo", "Second Learner")),))
    with engine.begin() as connection:
        student = connection.execute(text("""
            SELECT s.institution_id,s.user_id,s.roll_number
            FROM portal.students s JOIN portal.institutions i ON i.id=s.institution_id
            WHERE i.slug=:campus AND s.roll_number='CSE001'
        """), {"campus": campus}).one()
        user = add_staff(connection, student.institution_id, "staff-demo", "Morgan Demo", staff_password, (
            "professor", "assistant_professor", "mentor", "hod", "management", "admissions",
            "finance", "exam_cell", "academic_coordinator", "hr", "support", "hostel_transport", "user_admin",
        ))
        add_staff(connection, student.institution_id, "manager-demo", "Casey Demo", manager_password, ("management",))
        add_staff(connection, student.institution_id, "employee-demo", "Taylor Demo", employee_password, ("professor",))
        params = {"campus": student.institution_id, "user": user}
        connection.execute(text("""
            INSERT INTO portal.staff_mentee_scope (institution_id, user_id, binding_id, student_user_id)
            SELECT institution_id, user_id, id, :mentee FROM portal.staff_role_bindings
            WHERE institution_id = :campus AND user_id = :user AND role = 'mentor'
        """), {**params, "mentee": student.user_id})
        connection.execute(text("""
            INSERT INTO portal.staff_offering_scope(institution_id,user_id,binding_id,offering_id)
            SELECT b.institution_id,b.user_id,b.id,o.id FROM portal.staff_role_bindings b
            JOIN portal.course_offerings o USING(institution_id)
            WHERE (b.institution_id,b.user_id)=(:campus,:user) AND b.role IN ('professor','assistant_professor')
              AND o.published
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_department_scope(institution_id,user_id,binding_id,department_id)
            SELECT b.institution_id,b.user_id,b.id,d.id FROM portal.staff_role_bindings b
            JOIN portal.departments d USING(institution_id)
            WHERE (b.institution_id,b.user_id)=(:campus,:user) AND b.role IN ('hod','exam_cell','academic_coordinator')
        """), params)
        connection.execute(text("""
            INSERT INTO portal.admission_program_offerings(institution_id,program_id,offering_id)
            SELECT p.institution_id,p.id,o.id FROM portal.programs p JOIN portal.course_offerings o USING(institution_id)
            WHERE p.institution_id=:campus AND o.published
        """), params)
    engine.dispose()
    print(f"Institution: {campus}")
    print(f"Student ID: {student.roll_number}")
    print(f"Student password: {student_password}")
    print("Staff ID: staff-demo")
    print(f"Staff password: {staff_password}")
    print("Approver ID: manager-demo")
    print(f"Approver password: {manager_password}")
    print("Employee ID: employee-demo")
    print(f"Employee password: {employee_password}")


if __name__ == "__main__":
    main()
