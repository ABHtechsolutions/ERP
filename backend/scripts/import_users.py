"""Import real students and staff from CSV files into the portal database.

Safe by default: without --commit it checks every row, shows what it would do and writes nothing.
Each new person gets a random one-time password and must change it at first sign-in.
The passwords are written to a private file (--out) that is never committed. Send each person
their own password through a private channel, then delete the file.

Run from backend/ with the database OWNER connection (never put it in Vercel):

    export PORTAL_MIGRATION_DATABASE_URL='postgresql+psycopg://portal_owner:PASSWORD@HOST/DB'
    python -m scripts.import_users --institution mycollege --institution-name "My College" \
        --students students.csv --staff staff.csv            # dry run
    python -m scripts.import_users ... --commit               # really write

students.csv columns: roll_number, full_name, email, program_code, program_name, semester
staff.csv columns:    email, full_name, roles          (roles separated by ';', e.g. professor;mentor)
"""

import argparse
import csv
import os
import secrets
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url

from app.modules.auth import PASSWORDS


def rows(path: str, required: set[str]) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise SystemExit(f"{path}: missing column(s): {', '.join(sorted(missing))}")
        data = [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in reader]
    for number, row in enumerate(data, start=2):
        empty = [name for name in required if not row.get(name)]
        if empty:
            raise SystemExit(f"{path} line {number}: empty {', '.join(sorted(empty))}")
    return data


def new_user(connection: Connection, institution, password: str) -> str:
    user = connection.scalar(text("""
        INSERT INTO portal.users (password_hash, must_change_password) VALUES (:hash, true) RETURNING id
    """), {"hash": PASSWORDS.hash(password)})
    connection.execute(text("INSERT INTO portal.memberships (institution_id, user_id) VALUES (:i, :u)"),
                       {"i": institution, "u": user})
    return user


def import_students(connection: Connection, institution, data, credentials) -> tuple[int, int]:
    added = skipped = 0
    programs: dict[str, object] = {}
    for row in data:
        roll, email = row["roll_number"], row["email"].lower()
        exists = connection.scalar(text("""
            SELECT 1 FROM portal.students WHERE institution_id = :i AND roll_number = :roll
            UNION SELECT 1 FROM portal.student_logins WHERE institution_id = :i AND identifier = ANY(:ids)
        """), {"i": institution, "roll": roll, "ids": [email, roll.lower()]})
        if exists:
            skipped += 1
            continue
        code = row["program_code"]
        if code not in programs:
            programs[code] = connection.scalar(text("""
                SELECT id FROM portal.programs WHERE institution_id = :i AND code = :code
            """), {"i": institution, "code": code}) or connection.scalar(text("""
                INSERT INTO portal.programs (institution_id, code, name) VALUES (:i, :code, :name) RETURNING id
            """), {"i": institution, "code": code, "name": row["program_name"] or code})
        password = secrets.token_urlsafe(12)
        user = new_user(connection, institution, password)
        connection.execute(text("""
            INSERT INTO portal.student_logins (institution_id, user_id, identifier)
            VALUES (:i, :u, :email), (:i, :u, :roll)
        """), {"i": institution, "u": user, "email": email, "roll": roll.lower()})
        connection.execute(text("""
            INSERT INTO portal.students (institution_id, user_id, program_id, roll_number, full_name, semester, email)
            VALUES (:i, :u, :program, :roll, :name, :semester, :email)
        """), {"i": institution, "u": user, "program": programs[code], "roll": roll, "name": row["full_name"],
               "semester": int(row.get("semester") or 1), "email": email})
        credentials.append(("student", roll, email, password))
        added += 1
    return added, skipped


def import_staff(connection: Connection, institution, data, credentials) -> tuple[int, int]:
    added = skipped = 0
    for row in data:
        email = row["email"].lower()
        if connection.scalar(text("""
            SELECT 1 FROM portal.staff_logins WHERE institution_id = :i AND identifier = :email
        """), {"i": institution, "email": email}):
            skipped += 1
            continue
        roles = [role.strip() for role in row["roles"].split(";") if role.strip()]
        if not roles:
            raise SystemExit(f"Staff {email}: give at least one role")
        password = secrets.token_urlsafe(12)
        user = new_user(connection, institution, password)
        params = {"i": institution, "u": user, "email": email, "name": row["full_name"]}
        connection.execute(text("""
            INSERT INTO portal.staff_profiles (institution_id, user_id, full_name) VALUES (:i, :u, :name)
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_logins (institution_id, user_id, identifier) VALUES (:i, :u, :email)
        """), params)
        connection.execute(text("""
            INSERT INTO portal.staff_role_bindings (institution_id, user_id, role) VALUES (:i, :u, :role)
        """), [{**params, "role": role} for role in roles])
        credentials.append(("staff", email, email, password))
        added += 1
    return added, skipped


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--institution", required=True, help="institution code people type at sign-in (lowercase, no spaces)")
    parser.add_argument("--institution-name", required=True)
    parser.add_argument("--students", help="students CSV")
    parser.add_argument("--staff", help="staff CSV")
    parser.add_argument("--out", default="credentials.csv", help="where to write the one-time passwords")
    parser.add_argument("--commit", action="store_true", help="really write; without it nothing is saved")
    args = parser.parse_args()
    if not (args.students or args.staff):
        raise SystemExit("Give --students and/or --staff")
    slug = args.institution.strip().lower()
    if not slug.replace("-", "").isalnum():
        raise SystemExit("Institution code may contain only letters, numbers and hyphens")

    students = rows(args.students, {"roll_number", "full_name", "email", "program_code"}) if args.students else []
    staff = rows(args.staff, {"email", "full_name", "roles"}) if args.staff else []
    url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
    if any(word in str(os.environ["PORTAL_MIGRATION_DATABASE_URL"]) for word in ("PROJECTREF", "PASSWORD", "HOST")):
        raise SystemExit("The URL still contains the placeholder words PROJECTREF, PASSWORD or HOST. "
                         "Replace them with your real Supabase project reference, owner password and pooler host.")
    login = url.username or ""
    on_supabase_pooler = (url.host or "").endswith(".pooler.supabase.com")
    if login != "portal_owner" and not (on_supabase_pooler and login.startswith("portal_owner.")):
        raise SystemExit(f"PORTAL_MIGRATION_DATABASE_URL must log in as portal_owner (or portal_owner.PROJECTREF on the "
                         f"Supabase pooler). It currently uses '{login or '(none)'}'.")

    engine = create_engine(url)
    credentials: list[tuple[str, str, str, str]] = []
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            institution = connection.scalar(text("SELECT id FROM portal.institutions WHERE slug = :s"), {"s": slug})
            if institution is None:
                institution = connection.scalar(text("""
                    INSERT INTO portal.institutions (slug, name) VALUES (:s, :n) RETURNING id
                """), {"s": slug, "n": args.institution_name})
                print(f"Institution '{slug}' will be created.")
            if students:
                added, skipped = import_students(connection, institution, students, credentials)
                print(f"Students: {added} to add, {skipped} already exist.")
            if staff:
                added, skipped = import_staff(connection, institution, staff, credentials)
                print(f"Staff: {added} to add, {skipped} already exist.")
            if not args.commit:
                transaction.rollback()
                print("DRY RUN: nothing was saved. Add --commit to write.")
                return
            transaction.commit()
    finally:
        engine.dispose()

    out = Path(args.out)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["type", "roll_or_email", "login_email", "one_time_password", "institution_code"])
        writer.writerows([(*row, slug) for row in credentials])
    print(f"Saved. One-time passwords are in {out} (private file). Hand them out, then delete it.")


if __name__ == "__main__":
    sys.exit(main())
