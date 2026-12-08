"""Add tenant-scoped learning catalog, enrollments, materials and progress."""

from alembic import op

revision = "0002_student_learning"
down_revision = "0001_student_identity"
branch_labels = None
depends_on = None


def upgrade():
    statements = (
        "ALTER TABLE portal.institutions ADD COLUMN demo_only boolean NOT NULL DEFAULT false",
        """CREATE TABLE portal.departments (
            institution_id uuid NOT NULL REFERENCES portal.institutions,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            code text NOT NULL,
            name text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, code)
        )""",
        """CREATE TABLE portal.academic_years (
            institution_id uuid NOT NULL REFERENCES portal.institutions,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            label text NOT NULL,
            starts_on date NOT NULL,
            ends_on date NOT NULL CHECK (ends_on >= starts_on),
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, label)
        )""",
        """CREATE TABLE portal.semesters (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            academic_year_id uuid NOT NULL,
            label text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, academic_year_id, label),
            FOREIGN KEY (institution_id, academic_year_id) REFERENCES portal.academic_years
        )""",
        """CREATE TABLE portal.courses (
            institution_id uuid NOT NULL REFERENCES portal.institutions,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            department_id uuid NOT NULL,
            code text NOT NULL,
            title text NOT NULL,
            syllabus text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, code),
            FOREIGN KEY (institution_id, department_id) REFERENCES portal.departments
        )""",
        """CREATE TABLE portal.course_offerings (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            course_id uuid NOT NULL,
            semester_id uuid NOT NULL,
            published boolean NOT NULL DEFAULT false,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, id, course_id),
            UNIQUE (institution_id, course_id, semester_id),
            FOREIGN KEY (institution_id, course_id) REFERENCES portal.courses,
            FOREIGN KEY (institution_id, semester_id) REFERENCES portal.semesters
        )""",
        """CREATE TABLE portal.enrollments (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL,
            offering_id uuid NOT NULL,
            course_id uuid NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, id, course_id),
            UNIQUE (institution_id, user_id, offering_id),
            FOREIGN KEY (institution_id, user_id) REFERENCES portal.students (institution_id, user_id),
            FOREIGN KEY (institution_id, offering_id, course_id)
                REFERENCES portal.course_offerings (institution_id, id, course_id)
        )""",
        """CREATE TABLE portal.units (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            course_id uuid NOT NULL,
            position integer NOT NULL CHECK (position > 0),
            title text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, id, course_id),
            UNIQUE (institution_id, course_id, position),
            FOREIGN KEY (institution_id, course_id) REFERENCES portal.courses
        )""",
        """CREATE TABLE portal.lessons (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            unit_id uuid NOT NULL,
            course_id uuid NOT NULL,
            position integer NOT NULL CHECK (position > 0),
            title text NOT NULL,
            body text NOT NULL,
            published boolean NOT NULL DEFAULT false,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, id, course_id),
            UNIQUE (institution_id, unit_id, position),
            FOREIGN KEY (institution_id, unit_id, course_id) REFERENCES portal.units (institution_id, id, course_id)
        )""",
        """CREATE TABLE portal.materials (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            lesson_id uuid NOT NULL,
            filename text NOT NULL CHECK (filename ~ '^[A-Za-z0-9_-]+[.]txt$'),
            content text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, lesson_id, filename),
            FOREIGN KEY (institution_id, lesson_id) REFERENCES portal.lessons
        )""",
        """CREATE TABLE portal.lesson_progress (
            institution_id uuid NOT NULL,
            enrollment_id uuid NOT NULL,
            course_id uuid NOT NULL,
            lesson_id uuid NOT NULL,
            completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (institution_id, enrollment_id, lesson_id),
            FOREIGN KEY (institution_id, enrollment_id, course_id)
                REFERENCES portal.enrollments (institution_id, id, course_id),
            FOREIGN KEY (institution_id, lesson_id, course_id)
                REFERENCES portal.lessons (institution_id, id, course_id)
        )""",
    )
    for statement in statements:
        op.execute(statement)
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    user = "nullif(current_setting('portal.user_id', true), '')::uuid"
    policies = (
        ("semesters", "true"),
        ("enrollments", f"user_id = {user}"),
        ("course_offerings", """published AND EXISTS (
            SELECT 1 FROM portal.enrollments e
            WHERE (e.institution_id, e.offering_id) = (course_offerings.institution_id, course_offerings.id)
        )"""),
        ("courses", """EXISTS (
            SELECT 1 FROM portal.course_offerings o
            WHERE (o.institution_id, o.course_id) = (courses.institution_id, courses.id)
        )"""),
        ("units", """EXISTS (
            SELECT 1 FROM portal.courses c WHERE (c.institution_id, c.id) = (units.institution_id, units.course_id)
        )"""),
        ("lessons", """published AND EXISTS (
            SELECT 1 FROM portal.units u WHERE (u.institution_id, u.id) = (lessons.institution_id, lessons.unit_id)
        )"""),
        ("materials", """EXISTS (
            SELECT 1 FROM portal.lessons l WHERE (l.institution_id, l.id) = (materials.institution_id, materials.lesson_id)
        )"""),
        ("lesson_progress", """EXISTS (
            SELECT 1 FROM portal.enrollments e JOIN portal.course_offerings o
              ON (o.institution_id, o.id) = (e.institution_id, e.offering_id)
            WHERE (e.institution_id, e.id) = (lesson_progress.institution_id, lesson_progress.enrollment_id)
        ) AND EXISTS (
            SELECT 1 FROM portal.lessons l WHERE (l.institution_id, l.id) = (lesson_progress.institution_id, lesson_progress.lesson_id)
        )"""),
    )
    for table, condition in policies:
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY student_access ON portal.{table} TO portal_app USING (institution_id = {tenant} AND ({condition}))")
        op.execute(f"GRANT SELECT ON portal.{table} TO portal_app")
    op.execute("GRANT INSERT (institution_id, enrollment_id, course_id, lesson_id) ON portal.lesson_progress TO portal_app")


def downgrade():
    tables = ("lesson_progress", "materials", "lessons", "units", "enrollments", "course_offerings", "courses", "semesters")
    for table in tables:
        op.execute(f"DROP POLICY student_access ON portal.{table}")
    for table in tables:
        op.execute(f"DROP TABLE portal.{table}")
    op.execute("DROP TABLE portal.academic_years")
    op.execute("DROP TABLE portal.departments")
    op.execute("ALTER TABLE portal.institutions DROP COLUMN demo_only")
