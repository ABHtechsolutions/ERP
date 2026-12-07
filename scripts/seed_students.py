"""Create fictional student records for the local API or disposable database tests."""

import os
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from app.modules.auth import PASSWORDS


@dataclass(frozen=True)
class DemoStudent:
    institution: str
    institution_id: UUID
    user_id: UUID
    student_id: UUID
    email: str
    roll: str
    full_name: str


def seed(engine: Engine, prefix: str, password: str) -> Sequence[DemoStudent]:
    students = []
    password_hash = PASSWORDS.hash(password)
    with engine.begin() as connection:
        for campus in ("north", "south"):
            slug = f"{prefix}-{campus}"
            institution_id = connection.execute(text("""
                INSERT INTO portal.institutions (slug, name)
                VALUES (:slug, :name) RETURNING id
            """), {"slug": slug, "name": f"Demo {campus.title()} College"}).scalar_one()
            program_id = connection.execute(text("""
                INSERT INTO portal.programs (institution_id, code, name)
                VALUES (:institution, 'CSE', 'Computer Science') RETURNING id
            """), {"institution": institution_id}).scalar_one()
            for number in (1, 2):
                user_id = connection.execute(text("""
                    INSERT INTO portal.users (password_hash) VALUES (:hash) RETURNING id
                """), {"hash": password_hash}).scalar_one()
                person = {
                    "institution": institution_id,
                    "user_id": user_id,
                    "program": program_id,
                    "roll": f"CSE00{number}",
                    "email": f"student{number}@{slug}.example",
                    "name": f"{campus.title()} Student {number}",
                }
                connection.execute(text("""
                    INSERT INTO portal.memberships (institution_id, user_id)
                    VALUES (:institution, :user_id)
                """), person)
                connection.execute(text("""
                    INSERT INTO portal.student_logins (institution_id, user_id, identifier)
                    VALUES (:institution, :user_id, :identifier)
                """), [{**person, "identifier": identifier} for identifier in (person["email"], person["roll"].lower())])
                student_id = connection.execute(text("""
                    INSERT INTO portal.students
                        (institution_id, user_id, program_id, roll_number, full_name, semester, email)
                    VALUES (:institution, :user_id, :program, :roll, :name, 1, :email) RETURNING id
                """), person).scalar_one()
                students.append(DemoStudent(
                    slug, institution_id, user_id, student_id, person["email"], person["roll"], person["name"]
                ))
    return students


def main():
    load_dotenv()
    url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
    if url.host not in {"localhost", "127.0.0.1", "::1"} or url.database != "student_portal":
        raise SystemExit("Demo seeding requires the local student_portal database")
    prefix = f"demo-{secrets.token_hex(3)}"
    password = secrets.token_urlsafe(18)
    engine = create_engine(url)
    try:
        students = seed(engine, prefix, password)
    finally:
        engine.dispose()
    for student in students:
        print(f"{student.institution}  {student.roll}  {student.email}")
    print(f"Temporary password for these fictional students: {password}")


if __name__ == "__main__":
    main()
