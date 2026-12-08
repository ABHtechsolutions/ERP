"""Add published timed quizzes and private student attempts."""

from alembic import op

revision = "0012_student_quizzes"
down_revision = "0011_assignment_workflow"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.quizzes (
        institution_id uuid NOT NULL, offering_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(), code text NOT NULL, title text NOT NULL,
        due_at timestamptz NOT NULL, published boolean NOT NULL DEFAULT false,
        duration_minutes integer NOT NULL CHECK (duration_minutes BETWEEN 1 AND 180),
        attempt_limit integer NOT NULL CHECK (attempt_limit BETWEEN 1 AND 10),
        PRIMARY KEY (institution_id, offering_id, id), UNIQUE (institution_id, id),
        UNIQUE (institution_id, offering_id, code),
        FOREIGN KEY (institution_id, offering_id) REFERENCES portal.course_offerings
    )""")
    op.execute("""CREATE TABLE portal.quiz_questions (
        institution_id uuid NOT NULL, offering_id uuid NOT NULL, quiz_id uuid NOT NULL,
        position integer NOT NULL CHECK (position BETWEEN 1 AND 100), prompt text NOT NULL,
        choices text[] NOT NULL CHECK (cardinality(choices) BETWEEN 2 AND 10 AND array_position(choices, NULL) IS NULL),
        answer integer NOT NULL CHECK (answer BETWEEN 1 AND cardinality(choices)),
        PRIMARY KEY (institution_id, offering_id, quiz_id, position),
        FOREIGN KEY (institution_id, offering_id, quiz_id) REFERENCES portal.quizzes
    )""")
    op.execute("""CREATE TABLE portal.quiz_attempts (
        institution_id uuid NOT NULL, offering_id uuid NOT NULL, quiz_id uuid NOT NULL, user_id uuid NOT NULL,
        id uuid NOT NULL DEFAULT gen_random_uuid(), attempt_number integer NOT NULL CHECK (attempt_number > 0),
        started_at timestamptz NOT NULL DEFAULT statement_timestamp(), expires_at timestamptz NOT NULL,
        submitted_at timestamptz, answers jsonb, score integer, maximum_marks integer,
        PRIMARY KEY (institution_id, id), UNIQUE (institution_id, quiz_id, user_id, attempt_number),
        FOREIGN KEY (institution_id, offering_id, quiz_id) REFERENCES portal.quizzes,
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id),
        CHECK (expires_at > started_at),
        CHECK (submitted_at IS NULL OR (submitted_at <= expires_at AND answers IS NOT NULL
               AND maximum_marks > 0 AND score BETWEEN 0 AND maximum_marks))
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    user = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("quizzes", "quiz_questions", "quiz_attempts"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY student_quizzes ON portal.quizzes FOR SELECT TO portal_app USING (
        institution_id = {tenant} AND published AND EXISTS (
            SELECT 1 FROM portal.course_offerings o WHERE (o.institution_id, o.id) =
                (quizzes.institution_id, quizzes.offering_id))
    )""")
    for table in ("quiz_questions", "quiz_attempts"):
        own = f"AND user_id = {user}" if table == "quiz_attempts" else ""
        op.execute(f"""CREATE POLICY student_quiz_data ON portal.{table} FOR SELECT TO portal_app USING (
            institution_id = {tenant} {own} AND EXISTS (
                SELECT 1 FROM portal.quizzes q WHERE (q.institution_id, q.offering_id, q.id) =
                    ({table}.institution_id, {table}.offering_id, {table}.quiz_id))
        )""")
    op.execute("GRANT SELECT ON portal.quizzes, portal.quiz_attempts TO portal_app")
    op.execute("GRANT SELECT (institution_id, offering_id, quiz_id, position, prompt, choices) ON portal.quiz_questions TO portal_app")
    op.execute(f"""CREATE FUNCTION portal.start_quiz(target uuid) RETURNS uuid
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        subject uuid := {user};
        campus uuid := {tenant};
        quiz portal.quizzes%ROWTYPE;
        active_attempt uuid;
        attempts integer;
        moment timestamptz;
    BEGIN
        SELECT q.* INTO quiz FROM portal.quizzes q
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (q.institution_id, q.offering_id)
        JOIN portal.enrollments e ON (e.institution_id, e.offering_id, e.user_id) =
            (q.institution_id, q.offering_id, subject)
        WHERE q.institution_id = campus AND q.id = target AND q.published AND o.published;
        IF NOT FOUND THEN RETURN NULL; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('quiz:' || target || ':student:' || subject, 0));
        moment := clock_timestamp();
        SELECT id INTO active_attempt FROM portal.quiz_attempts
        WHERE institution_id = campus AND quiz_id = target AND user_id = subject AND submitted_at IS NULL AND expires_at > moment
        ORDER BY attempt_number DESC LIMIT 1;
        IF FOUND THEN RETURN active_attempt; END IF;
        SELECT count(*) INTO attempts FROM portal.quiz_attempts
        WHERE institution_id = campus AND quiz_id = target AND user_id = subject;
        IF attempts >= quiz.attempt_limit OR quiz.due_at <= moment OR NOT EXISTS (
            SELECT 1 FROM portal.quiz_questions WHERE institution_id = campus AND quiz_id = target
        ) THEN RETURN NULL; END IF;
        INSERT INTO portal.quiz_attempts (institution_id, offering_id, quiz_id, user_id, attempt_number, started_at, expires_at)
        VALUES (campus, quiz.offering_id, target, subject, attempts + 1, moment,
                least(quiz.due_at, moment + make_interval(mins => quiz.duration_minutes))) RETURNING id INTO active_attempt;
        RETURN active_attempt;
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.finish_quiz(target uuid, response jsonb) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        attempt portal.quiz_attempts%ROWTYPE;
        moment timestamptz;
        total integer;
        correct integer;
    BEGIN
        SELECT a.* INTO attempt FROM portal.quiz_attempts a
        JOIN portal.quizzes q ON (q.institution_id, q.offering_id, q.id) = (a.institution_id, a.offering_id, a.quiz_id)
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (q.institution_id, q.offering_id)
        WHERE a.institution_id = {tenant} AND a.user_id = {user} AND a.id = target
          AND q.published AND o.published FOR UPDATE OF a;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF attempt.submitted_at IS NOT NULL THEN
            IF attempt.answers = response THEN RETURN 'ok'; ELSE RETURN 'closed'; END IF;
        END IF;
        moment := clock_timestamp();
        IF moment > attempt.expires_at THEN RETURN 'closed'; END IF;
        IF jsonb_typeof(response) IS DISTINCT FROM 'object' OR EXISTS (
            SELECT 1 FROM jsonb_each_text(response) r
            LEFT JOIN portal.quiz_questions q ON q.institution_id = attempt.institution_id AND q.quiz_id = attempt.quiz_id
                AND q.position::text = r.key
            WHERE q.position IS NULL OR NOT EXISTS (
                SELECT 1 FROM generate_series(1, cardinality(q.choices)) choices(position)
                WHERE choices.position::text = r.value)
        ) THEN RETURN 'invalid'; END IF;
        SELECT count(*), count(*) FILTER (WHERE answer::text = response->>position::text) INTO total, correct
        FROM portal.quiz_questions WHERE institution_id = attempt.institution_id AND quiz_id = attempt.quiz_id;
        UPDATE portal.quiz_attempts SET submitted_at = moment, answers = response, score = correct, maximum_marks = total
        WHERE institution_id = attempt.institution_id AND id = target;
        RETURN 'ok';
    END $$""")
    for function in ("start_quiz(uuid)", "finish_quiz(uuid, jsonb)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    raise RuntimeError("This migration owns recorded quiz attempts and has no destructive downgrade.")
