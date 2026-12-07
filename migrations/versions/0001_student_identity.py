"""Create institution, identity, student and revocable authentication records."""

from alembic import op

revision = "0001_student_identity"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    statements = (
        "CREATE SCHEMA portal",
        """CREATE TABLE portal.institutions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
            name text NOT NULL,
            active boolean NOT NULL DEFAULT true
        )""",
        """CREATE TABLE portal.users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            password_hash text NOT NULL,
            active boolean NOT NULL DEFAULT true
        )""",
        """CREATE TABLE portal.memberships (
            institution_id uuid NOT NULL REFERENCES portal.institutions,
            user_id uuid NOT NULL REFERENCES portal.users,
            active boolean NOT NULL DEFAULT true,
            PRIMARY KEY (institution_id, user_id)
        )""",
        """CREATE TABLE portal.student_logins (
            institution_id uuid NOT NULL,
            user_id uuid NOT NULL,
            identifier text NOT NULL CHECK (identifier <> '' AND identifier = lower(btrim(identifier))),
            PRIMARY KEY (institution_id, identifier),
            FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships
        )""",
        """CREATE TABLE portal.programs (
            institution_id uuid NOT NULL REFERENCES portal.institutions,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            code text NOT NULL,
            name text NOT NULL,
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, code)
        )""",
        """CREATE TABLE portal.students (
            institution_id uuid NOT NULL,
            id uuid NOT NULL DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL,
            program_id uuid NOT NULL,
            roll_number text NOT NULL CHECK (btrim(roll_number) <> ''),
            full_name text NOT NULL,
            semester smallint NOT NULL CHECK (semester > 0),
            email text,
            mobile text,
            emergency_contact text,
            address text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (institution_id, id),
            UNIQUE (institution_id, user_id),
            UNIQUE (institution_id, roll_number),
            FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships,
            FOREIGN KEY (institution_id, program_id) REFERENCES portal.programs
        )""",
        """CREATE TABLE portal.sessions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            institution_id uuid NOT NULL,
            user_id uuid NOT NULL,
            refresh_digest bytea NOT NULL CHECK (octet_length(refresh_digest) = 32),
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships
        )""",
        """CREATE TABLE portal.used_refresh_tokens (
            session_id uuid NOT NULL REFERENCES portal.sessions ON DELETE CASCADE,
            digest bytea NOT NULL CHECK (octet_length(digest) = 32),
            PRIMARY KEY (session_id, digest)
        )""",
        """CREATE TABLE portal.login_failures (
            rate_key bytea NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )""",
        "CREATE INDEX login_failures_key_time_idx ON portal.login_failures (rate_key, occurred_at)",
        "CREATE INDEX login_failures_time_idx ON portal.login_failures (occurred_at)",
        "ALTER TABLE portal.students ENABLE ROW LEVEL SECURITY",
        """CREATE POLICY student_self ON portal.students TO portal_app
        USING (
            institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid
            AND user_id = nullif(current_setting('portal.user_id', true), '')::uuid
        )""",
        "ALTER TABLE portal.programs ENABLE ROW LEVEL SECURITY",
        """CREATE POLICY program_institution ON portal.programs TO portal_app
        USING (institution_id = nullif(current_setting('portal.institution_id', true), '')::uuid)""",
        "GRANT USAGE ON SCHEMA portal TO portal_app",
        """GRANT SELECT ON portal.institutions, portal.users, portal.memberships,
            portal.student_logins, portal.programs, portal.students, portal.sessions,
            portal.used_refresh_tokens, portal.login_failures TO portal_app""",
        """GRANT UPDATE (mobile, emergency_contact, address, updated_at)
            ON portal.students TO portal_app""",
        "GRANT INSERT ON portal.sessions, portal.used_refresh_tokens, portal.login_failures TO portal_app",
        "GRANT UPDATE (refresh_digest, revoked_at) ON portal.sessions TO portal_app",
    )
    for statement in statements:
        op.execute(statement)


def downgrade():
    for name in (
        "login_failures", "used_refresh_tokens", "sessions", "students",
        "programs", "student_logins", "memberships", "users", "institutions",
    ):
        op.execute(f"DROP TABLE portal.{name}")
    op.execute("DROP SCHEMA portal")
