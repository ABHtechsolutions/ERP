"""Populate the local demo catalog without replacing data from previous runs."""

import os
import secrets
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.engine import make_url

from app.core.pdf import text_pdf
from app.modules.auth import PASSWORDS

CAMPUSES = (
    ("demo-north", "Northfield College of Engineering", ("Aarav Mehta", "Ishita Rao")),
    ("demo-south", "Southridge Institute of Technology", ("Anaya Sen",)),
)

CATALOG = (
    ("CS204", "Data Structures", "Explore how common data structures store and retrieve records.", (
        ("Binary Search Trees", "A binary search tree places smaller keys on the left and larger keys on the right. In-order traversal returns keys in sorted order."),
        ("Tree Traversal", "Compare pre-order, in-order and post-order traversal. Trace each order on a three-node tree."),
    )),
    ("CS205", "Database Management Systems", "Learn relation design, keys and normalization.", (
        ("Introduction to Normalization", "Normalization organizes a schema around dependencies to reduce inconsistent updates and duplicated data."),
        ("Primary and Foreign Keys", "Use primary keys to identify rows and foreign keys to constrain relationships between tables."),
    )),
)


def seed_hall_ticket(connection: Connection, scope: dict, institution: str, student: str, roll: str) -> None:
    exam = connection.execute(text("""
        SELECT id, title, starts_at, room FROM portal.exam_sessions
        WHERE institution_id = :institution_id AND offering_id = :offering_id
          AND reference = 'DEMO-FINAL'
    """), scope).one_or_none()
    if exam is None:
        return
    exam_time = exam.starts_at.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    pdf = text_pdf(("ABH Student Portal - DEMO HALL TICKET", institution,
                           f"Student: {student} ({roll})", exam.title, exam_time,
                           f"Venue: {exam.room or 'To be announced'}", "Fictional sample - not valid for admission"))
    connection.execute(text("""
        INSERT INTO portal.hall_tickets (institution_id, offering_id, exam_id, user_id, pdf)
        VALUES (:institution_id, :offering_id, :exam_id, :user_id, :pdf)
        ON CONFLICT (institution_id, offering_id, exam_id, user_id) DO NOTHING
    """), {**scope, "exam_id": exam.id, "pdf": pdf})


def get_or_insert(connection: Connection, table: str, values: dict, key: tuple[str, ...]):
    # Table and column names come only from this module's fixed schema definitions.
    columns = ", ".join(values)
    parameters = ", ".join(f":{column}" for column in values)
    conditions = " AND ".join(f"{column} = :{column}" for column in key)
    return connection.execute(text(f"""
        WITH inserted AS (
            INSERT INTO portal.{table} ({columns}) VALUES ({parameters})
            ON CONFLICT ({", ".join(key)}) DO NOTHING RETURNING id
        )
        SELECT id FROM inserted
        UNION ALL
        SELECT id FROM portal.{table} WHERE {conditions} AND NOT EXISTS (SELECT 1 FROM inserted)
    """), values).scalar_one()


def seed_class_sessions(connection: Connection, institution_id, offering_id) -> None:
    connection.execute(text("""
        INSERT INTO portal.class_sessions
            (institution_id, offering_id, reference, title, starts_at, ends_at, original_starts_at,
             instructor_name, classroom, status, published, attendance_published_at)
        SELECT :institution_id, :offering_id, sample.reference, sample.title,
               (day.local_date + sample.day_shift + time '10:00') AT TIME ZONE 'Asia/Kolkata',
               (day.local_date + sample.day_shift + time '11:00') AT TIME ZONE 'Asia/Kolkata',
               (day.local_date + sample.original_shift + time '10:00') AT TIME ZONE 'Asia/Kolkata',
               'Demo Instructor', 'Room 204', sample.status, true,
               CASE WHEN sample.reference = 'DEMO-PAST' THEN statement_timestamp() END
        FROM (SELECT CAST(timezone('Asia/Kolkata', statement_timestamp()) AS date) AS local_date) day
        CROSS JOIN (VALUES
            ('DEMO-PAST', 'Previous class', -1, NULL, 'scheduled'),
            ('DEMO-TODAY', 'Course workshop', 0, NULL, 'scheduled'),
            ('DEMO-MOVED', 'Rescheduled workshop', 2, 1, 'rescheduled'),
            ('DEMO-CANCELLED', 'Cancelled workshop', 3, NULL, 'cancelled')
        ) AS sample(reference, title, day_shift, original_shift, status)
        ON CONFLICT (institution_id, offering_id, reference) DO NOTHING
    """), {"institution_id": institution_id, "offering_id": offering_id})


def seed(engine: Engine, password: str, campuses=CAMPUSES) -> None:
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(271208502)"))
        for slug, name, names in campuses:
            tenant = get_or_insert(connection, "institutions", {
                "slug": slug, "name": name, "demo_only": True,
            }, ("slug",))
            demo_only = connection.execute(text("""
                SELECT demo_only FROM portal.institutions WHERE id = :tenant
            """), {"tenant": tenant}).scalar_one()
            if not demo_only:
                raise RuntimeError(f"Reserved demo slug {slug} already belongs to a non-demo institution")
            scope = {"institution_id": tenant}
            connection.execute(text("""
                INSERT INTO portal.academic_settings (institution_id, timezone, minimum_attendance)
                VALUES (:institution_id, 'Asia/Kolkata', 75)
                ON CONFLICT (institution_id) DO NOTHING
            """), scope)
            department = get_or_insert(connection, "departments", {
                **scope, "code": "CSE", "name": "Computer Science and Engineering",
            }, ("institution_id", "code"))
            program = get_or_insert(connection, "programs", {
                **scope, "code": "BTECH-CSE", "name": "B.Tech Computer Science and Engineering",
            }, ("institution_id", "code"))
            year = get_or_insert(connection, "academic_years", {
                **scope, "label": "2026–27", "starts_on": date(2026, 7, 1), "ends_on": date(2027, 6, 30),
            }, ("institution_id", "label"))
            semester = get_or_insert(connection, "semesters", {
                **scope, "academic_year_id": year, "label": "Semester 4",
            }, ("institution_id", "academic_year_id", "label"))
            offering_ids = []
            now = datetime.now(UTC).replace(second=0, microsecond=0)
            for code, title, syllabus, lessons in CATALOG:
                catalog = get_or_insert(connection, "courses", {
                    **scope, "department_id": department, "code": code, "title": title, "syllabus": syllabus,
                }, ("institution_id", "code"))
                offering = get_or_insert(connection, "course_offerings", {
                    **scope, "course_id": catalog, "semester_id": semester, "published": True,
                }, ("institution_id", "course_id", "semester_id"))
                offering_ids.append((offering, catalog))
                seed_class_sessions(connection, tenant, offering)
                if code == "CS204":
                    get_or_insert(connection, "exam_sessions", {
                        **scope, "offering_id": offering, "reference": "DEMO-FINAL", "title": "Data Structures exam",
                        "starts_at": now + timedelta(days=7), "ends_at": now + timedelta(days=7, hours=2),
                        "room": "Exam Hall 1", "status": "scheduled", "published_at": now,
                    }, ("institution_id", "offering_id", "reference"))
                    connection.execute(text("""
                        INSERT INTO portal.assignments
                            (institution_id, offering_id, code, title, instructions, due_at, published, maximum_marks, file_types)
                        VALUES (:institution_id, :offering_id, 'BST-01', 'Binary Search Tree Exercise',
                                'Draw a binary search tree for 8, 3, 10, 1 and 6. List its in-order traversal and explain each step.',
                                statement_timestamp() + interval '30 days', true, 20, ARRAY['pdf','docx','zip'])
                        ON CONFLICT (institution_id, offering_id, code)
                        DO UPDATE SET maximum_marks = COALESCE(assignments.maximum_marks, EXCLUDED.maximum_marks),
                            file_types = CASE WHEN assignments.file_types = ARRAY['pdf'] THEN EXCLUDED.file_types
                                              ELSE assignments.file_types END,
                            instructions = replace(assignments.instructions, ' Upload your answer as a PDF.', '')
                        WHERE assignments.maximum_marks IS NULL OR assignments.file_types = ARRAY['pdf']
                    """), {**scope, "offering_id": offering})
                    seed_assessments(connection, tenant, offering, password, now)
                elif code == "CS205":
                    teacher = seed_service_account(connection, tenant, "demo-teacher", password, ())
                    connection.execute(text("""
                        INSERT INTO portal.assignment_reviewers (institution_id, offering_id, user_id)
                        VALUES (:institution_id, :offering_id, :teacher) ON CONFLICT DO NOTHING
                    """), {**scope, "offering_id": offering, "teacher": teacher})
                unit = get_or_insert(connection, "units", {
                    **scope, "course_id": catalog, "position": 1, "title": "Unit 1 · Foundations",
                }, ("institution_id", "course_id", "position"))
                for position, (heading, body) in enumerate(lessons, start=1):
                    lesson = get_or_insert(connection, "lessons", {
                        **scope, "unit_id": unit, "course_id": catalog, "position": position,
                        "title": heading, "body": body, "published": True,
                    }, ("institution_id", "unit_id", "position"))
                    get_or_insert(connection, "materials", {
                        **scope, "lesson_id": lesson, "filename": f"{code}-lesson-{position}-notes.txt",
                        "content": f"{heading}\n\n{body}\n\nPractice: Explain this concept in your own words.\n",
                    }, ("institution_id", "lesson_id", "filename"))

            for index, full_name in enumerate(names, 1):
                roll = f"CSE00{index}"
                email = f"student{index}@{slug}.example"
                params = {**scope, "roll": roll, "email": email, "full_name": full_name, "program": program}
                user_id = connection.execute(text("""
                    SELECT l.user_id FROM portal.student_logins l
                    WHERE l.institution_id = :institution_id AND l.identifier = :email
                """), params).scalar_one_or_none()
                if user_id is None:
                    user_id = connection.execute(text("""
                        INSERT INTO portal.users (password_hash) VALUES (:hash) RETURNING id
                    """), {"hash": PASSWORDS.hash(password)}).scalar_one()
                    params["user_id"] = user_id
                    connection.execute(text("""
                        INSERT INTO portal.memberships (institution_id, user_id)
                        VALUES (:institution_id, :user_id)
                    """), params)
                    connection.execute(text("""
                        INSERT INTO portal.students
                          (institution_id, user_id, program_id, roll_number, full_name, semester, email)
                        VALUES (:institution_id, :user_id, :program, :roll, :full_name, 4, :email)
                    """), params)
                    connection.execute(text("""
                        INSERT INTO portal.student_logins (institution_id, user_id, identifier)
                        VALUES (:institution_id, :user_id, :email), (:institution_id, :user_id, lower(:roll))
                    """), params)
                get_or_insert(connection, "fee_invoices", {
                    **scope, "user_id": user_id, "reference": "DEMO-FEE-01",
                    "description": "Semester 4 tuition (fictional)",
                    "due_on": now.date() + timedelta(days=21), "amount_paise": 500000,
                }, ("institution_id", "user_id", "reference"))
                result_id = get_or_insert(connection, "term_results", {
                    **scope, "user_id": user_id, "semester_id": semester, "version": 1,
                    "gpa_scale": 10, "sgpa": 8, "cgpa": 8, "promotion_status": "Promoted", "published_at": now,
                }, ("institution_id", "user_id", "semester_id", "version"))
                for offering, catalog in offering_ids[:1] if index == 2 else offering_ids:
                    get_or_insert(connection, "enrollments", {
                        **scope, "user_id": user_id, "offering_id": offering, "course_id": catalog,
                    }, ("institution_id", "user_id", "offering_id"))
                    connection.execute(text("""
                        INSERT INTO portal.attendance_marks
                            (institution_id, offering_id, session_id, user_id, status, credit)
                        SELECT institution_id, offering_id, id, :user_id, :status, :credit
                        FROM portal.class_sessions
                        WHERE institution_id = :institution_id AND offering_id = :offering_id
                          AND reference = 'DEMO-PAST'
                        ON CONFLICT (institution_id, offering_id, session_id, user_id) DO NOTHING
                    """), {**scope, "offering_id": offering, "user_id": user_id,
                           "status": "absent" if index == 2 else "present", "credit": 0 if index == 2 else 1})
                    connection.execute(text("""
                        INSERT INTO portal.exam_registrations (institution_id, offering_id, exam_id, user_id, eligibility)
                        SELECT institution_id, offering_id, id, :user_id, 'eligible'
                        FROM portal.exam_sessions WHERE institution_id = :institution_id
                          AND offering_id = :offering_id AND reference = 'DEMO-FINAL'
                        ON CONFLICT DO NOTHING
                    """), {**scope, "offering_id": offering, "user_id": user_id})
                    if index == 1:
                        seed_hall_ticket(connection, {**scope, "offering_id": offering, "user_id": user_id},
                                         name, full_name, roll)
                    connection.execute(text("""
                        INSERT INTO portal.term_result_lines (institution_id, result_id, user_id, semester_id,
                            offering_id, course_code, course_title, internal_marks, external_marks, total_marks, grade)
                        SELECT institution_id, :result_id, :user_id, :semester_id, :offering_id,
                               code, title, 28, 52, 80, 'A'
                        FROM portal.courses WHERE (institution_id, id) = (:institution_id, :course_id)
                        ON CONFLICT DO NOTHING
                    """), {**scope, "result_id": result_id, "user_id": user_id, "semester_id": semester,
                           "offering_id": offering, "course_id": catalog})



def seed_assessments(connection: Connection, institution, offering, password: str, now) -> None:
    params = {"institution_id": institution, "offering_id": offering}
    quiz = get_or_insert(connection, "quizzes", {
        **params, "code": "BST-QUIZ", "title": "Binary Search Trees Quiz", "due_at": now + timedelta(days=30),
        "published": True, "duration_minutes": 10, "attempt_limit": 2,
    }, ("institution_id", "offering_id", "code"))
    questions = [
        ("Which traversal lists the keys of a BST in sorted order?", ["Pre-order", "In-order", "Post-order"], 2),
        ("Where do smaller keys belong relative to a node?", ["Left subtree", "Right subtree", "Either subtree"], 1),
        ("How many children can a binary tree node have at most?", ["One", "Two", "Three"], 2),
    ]
    for position, (prompt, choices, answer) in enumerate(questions, 1):
        connection.execute(text("""
            INSERT INTO portal.quiz_questions (institution_id, offering_id, quiz_id, position, prompt, choices, answer)
            VALUES (:institution_id, :offering_id, :quiz, :position, :prompt, :choices, :answer)
            ON CONFLICT DO NOTHING
        """), {**params, "quiz": quiz, "position": position, "prompt": prompt, "choices": choices, "answer": answer})

    reviewer = seed_service_account(connection, institution, "demo-reviewer", password, ("leave", "exam", "revaluation", "attendance", "support", "announcements", "finance", "documents"))
    connection.execute(text("""
        INSERT INTO portal.support_category_routes (institution_id,category,assignee_id)
        VALUES (:institution_id,'fees',:assignee),(:institution_id,'certificate',:assignee)
        ON CONFLICT DO NOTHING
    """), {**params, "assignee": reviewer})
    seed_service_account(connection, institution, "demo-approver", password, ("management",))
    connection.execute(text("""
        INSERT INTO portal.assignment_reviewers (institution_id, offering_id, user_id)
        VALUES (:institution_id, :offering_id, :user) ON CONFLICT DO NOTHING
    """), {**params, "user": reviewer})


def seed_service_account(connection, institution, identifier, password, permissions):
    params = {"institution_id": institution, "identifier": identifier}
    user = connection.scalar(text("""
        SELECT user_id FROM portal.student_logins WHERE institution_id = :institution_id AND identifier = :identifier
    """), params)
    if user is None:
        user = connection.scalar(text("""
            INSERT INTO portal.users (password_hash) VALUES (:hash) RETURNING id
        """), {"hash": PASSWORDS.hash(password)})
        connection.execute(text("""
            INSERT INTO portal.memberships (institution_id, user_id) VALUES (:institution_id, :user)
        """), {**params, "user": user})
        connection.execute(text("""
            INSERT INTO portal.student_logins (institution_id, user_id, identifier)
            VALUES (:institution_id, :user, :identifier)
        """), {**params, "user": user})
    connection.execute(text("""
        INSERT INTO portal.student_service_staff (institution_id, user_id, permission)
        SELECT :institution_id, :user, permission FROM unnest(CAST(:permissions AS text[])) AS permission
        ON CONFLICT DO NOTHING
    """), {**params, "user": user, "permissions": list(permissions)})
    return user


def main():
    load_dotenv()
    if os.getenv("PORTAL_ENV") != "development" or os.getenv("PORTAL_DEMO_ENABLED") != "1":
        raise SystemExit("Demo seeding requires explicit local development mode")
    url = make_url(os.environ["PORTAL_MIGRATION_DATABASE_URL"])
    if url.drivername != "postgresql+psycopg" or url.host not in {"127.0.0.1", "localhost", "::1"} or url.database != "student_portal":
        raise SystemExit("Demo seeding requires the local student_portal PostgreSQL database")
    state = Path(".demo")
    state.mkdir(mode=0o700, exist_ok=True)
    password_path = state / "student-password"
    try:
        fd = os.open(password_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w") as file:
            file.write(secrets.token_urlsafe(18) + "\n")
    password = password_path.read_text().strip()
    if len(password) < 16:
        raise SystemExit("Demo password file is incomplete. Restore the local password file before reseeding.")
    engine = create_engine(url)
    try:
        seed(engine, password)
    finally:
        engine.dispose()
    print("Demo accounts and courses are seeded. Initial password file: .demo/student-password")


if __name__ == "__main__":
    main()
