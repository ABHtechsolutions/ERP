"""Add assignment drafts, comments and course-scoped assessment reviews."""

from alembic import op

revision = "0011_assignment_workflow"
down_revision = "0010_student_hall_tickets"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.assignments
        ADD COLUMN file_types text[] NOT NULL DEFAULT ARRAY['pdf']::text[]
        CHECK (cardinality(file_types) > 0 AND array_position(file_types, NULL) IS NULL
               AND file_types <@ ARRAY['pdf','docx','zip']::text[])""")
    op.execute("""ALTER TABLE portal.assignment_submissions
        ADD COLUMN comment text NOT NULL DEFAULT '' CHECK (char_length(comment) <= 2000)""")
    op.execute("GRANT INSERT (comment) ON portal.assignment_submissions TO portal_app")
    op.execute("""CREATE TABLE portal.assignment_drafts (
        institution_id uuid NOT NULL, offering_id uuid NOT NULL, assignment_id uuid NOT NULL, user_id uuid NOT NULL,
        filename text CHECK (char_length(filename) BETWEEN 5 AND 180),
        file_data bytea CHECK (octet_length(file_data) BETWEEN 1 AND 5242880),
        comment text NOT NULL CHECK (char_length(comment) <= 2000),
        updated_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        PRIMARY KEY (institution_id, offering_id, assignment_id, user_id),
        CHECK ((filename IS NULL) = (file_data IS NULL)),
        FOREIGN KEY (institution_id, offering_id, assignment_id) REFERENCES portal.assignments,
        FOREIGN KEY (institution_id, user_id, offering_id)
            REFERENCES portal.enrollments (institution_id, user_id, offering_id)
    )""")
    op.execute("""CREATE TABLE portal.assignment_reviewers (
        institution_id uuid NOT NULL, offering_id uuid NOT NULL, user_id uuid NOT NULL,
        PRIMARY KEY (institution_id, offering_id, user_id),
        FOREIGN KEY (institution_id, offering_id) REFERENCES portal.course_offerings,
        FOREIGN KEY (institution_id, user_id) REFERENCES portal.memberships
    )""")
    op.execute("""CREATE TABLE portal.assignment_reviews (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        institution_id uuid NOT NULL, receipt_id uuid NOT NULL, reviewer_id uuid NOT NULL,
        state text NOT NULL CHECK (state IN ('Under review', 'Graded', 'Resubmit')),
        score integer, feedback text NOT NULL CHECK (char_length(feedback) <= 2000),
        resubmit_until timestamptz, reviewed_at timestamptz NOT NULL DEFAULT statement_timestamp(),
        FOREIGN KEY (institution_id, receipt_id) REFERENCES portal.assignment_submissions (institution_id, receipt_id),
        FOREIGN KEY (institution_id, reviewer_id) REFERENCES portal.memberships,
        CHECK ((state = 'Graded' AND score IS NOT NULL AND score >= 0 AND resubmit_until IS NULL)
               OR (state = 'Resubmit' AND score IS NULL AND resubmit_until > reviewed_at
                   AND btrim(feedback) <> '')
               OR (state = 'Under review' AND score IS NULL AND resubmit_until IS NULL))
    )""")
    op.execute("CREATE INDEX assignment_reviews_receipt ON portal.assignment_reviews (institution_id, receipt_id, id DESC)")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    user = "nullif(current_setting('portal.user_id', true), '')::uuid"
    for table in ("assignment_drafts", "assignment_reviewers", "assignment_reviews"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY draft_owner ON portal.assignment_drafts TO portal_app USING (
        institution_id = {tenant} AND user_id = {user} AND EXISTS (
            SELECT 1 FROM portal.assignments a WHERE (a.institution_id, a.offering_id, a.id)
                = (assignment_drafts.institution_id, assignment_drafts.offering_id, assignment_drafts.assignment_id)
        )
    )""")
    op.execute(f"""CREATE POLICY reviewer_identity ON portal.assignment_reviewers FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND user_id = {user})""")
    op.execute(f"""CREATE POLICY review_student_read ON portal.assignment_reviews FOR SELECT TO portal_app
        USING (institution_id = {tenant} AND EXISTS (
            SELECT 1 FROM portal.assignment_submissions s WHERE (s.institution_id, s.receipt_id)
                = (assignment_reviews.institution_id, assignment_reviews.receipt_id)
        ))""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON portal.assignment_drafts TO portal_app")
    op.execute("GRANT SELECT ON portal.assignment_reviewers, portal.assignment_reviews TO portal_app")

    op.execute("""CREATE FUNCTION portal.assignment_open(assignment uuid, due timestamptz)
        RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog AS $$
        SELECT coalesce((
            SELECT CASE r.state
                WHEN 'Resubmit' THEN r.resubmit_until >= statement_timestamp()
                WHEN 'Under review' THEN false WHEN 'Graded' THEN false
                ELSE due >= statement_timestamp() END
            FROM portal.assignment_submissions s
            LEFT JOIN LATERAL (
                SELECT state, resubmit_until FROM portal.assignment_reviews
                WHERE (institution_id, receipt_id) = (s.institution_id, s.receipt_id)
                ORDER BY id DESC LIMIT 1
            ) r ON true
            WHERE s.assignment_id = assignment
            ORDER BY s.attempt_number DESC LIMIT 1
        ), due >= statement_timestamp())
        $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.assignment_open(uuid, timestamptz) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.assignment_open(uuid, timestamptz) TO portal_app")
    op.execute(f"""ALTER POLICY student_submit ON portal.assignment_submissions WITH CHECK (
        institution_id = {tenant} AND user_id = {user} AND EXISTS (
            SELECT 1 FROM portal.assignments a
            WHERE (a.institution_id, a.offering_id, a.id) =
                  (assignment_submissions.institution_id, assignment_submissions.offering_id, assignment_submissions.assignment_id)
            AND portal.assignment_open(a.id, a.due_at)
        ))""")

    op.execute(f"""CREATE FUNCTION portal.review_queue(target uuid DEFAULT NULL)
        RETURNS TABLE(receipt_id uuid, title text, student text, filename text, comment text,
                      maximum_marks integer, status text, score integer, feedback text, resubmit_until timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT s.receipt_id, a.title, st.full_name, s.filename, s.comment, a.maximum_marks,
               coalesce(result.state, 'Submitted'), result.score, result.feedback, result.resubmit_until
        FROM portal.assignment_reviewers ar
        JOIN portal.assignments a USING (institution_id, offering_id)
        JOIN portal.assignment_submissions s ON (s.institution_id, s.offering_id, s.assignment_id) =
            (a.institution_id, a.offering_id, a.id)
        JOIN portal.students st ON (st.institution_id, st.user_id) = (s.institution_id, s.user_id)
        LEFT JOIN LATERAL (
            SELECT state, score, feedback, resubmit_until FROM portal.assignment_reviews r
            WHERE (r.institution_id, r.receipt_id) = (s.institution_id, s.receipt_id) ORDER BY id DESC LIMIT 1
        ) result ON true
        WHERE ar.institution_id = {tenant} AND ar.user_id = {user} AND ar.user_id <> s.user_id AND a.published
          AND (target IS NULL OR target = s.receipt_id)
          AND NOT EXISTS (SELECT 1 FROM portal.assignment_submissions next
              WHERE (next.institution_id, next.offering_id, next.assignment_id, next.user_id) =
                    (s.institution_id, s.offering_id, s.assignment_id, s.user_id) AND next.attempt_number > s.attempt_number)
        ORDER BY s.submitted_at DESC, s.receipt_id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.review_file(target uuid)
        RETURNS TABLE(filename text, file_data bytea) LANGUAGE sql STABLE
        SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT s.filename, s.file_data FROM portal.assignment_submissions s
        JOIN portal.review_queue(target) q USING (receipt_id)
        WHERE s.institution_id = {tenant}
        $$""")
    op.execute(f"""CREATE FUNCTION portal.record_assignment_review(
        target uuid, decision text, marks integer, message text, reopen_until timestamptz
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE
        submitted portal.assignment_submissions%ROWTYPE;
        current_review record;
    BEGIN
        SELECT * INTO submitted FROM portal.assignment_submissions
        WHERE institution_id = {tenant} AND receipt_id = target;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended(
            'assignment:' || submitted.assignment_id || ':student:' || submitted.user_id, 0));
        SELECT * INTO current_review FROM portal.review_queue(target);
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF current_review.status = decision AND current_review.score IS NOT DISTINCT FROM marks
           AND current_review.feedback IS NOT DISTINCT FROM message
           AND current_review.resubmit_until IS NOT DISTINCT FROM reopen_until THEN RETURN 'ok'; END IF;
        IF current_review.status NOT IN ('Submitted', 'Under review') THEN RETURN 'closed'; END IF;
        IF NOT (
            (decision = 'Graded' AND marks IS NOT NULL AND marks BETWEEN 0 AND current_review.maximum_marks
                AND reopen_until IS NULL)
            OR (decision = 'Resubmit' AND marks IS NULL AND reopen_until > statement_timestamp() AND btrim(message) <> '')
            OR (decision = 'Under review' AND marks IS NULL AND reopen_until IS NULL)
        ) IS TRUE OR message IS NULL OR char_length(message) > 2000 THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.assignment_reviews (institution_id, receipt_id, reviewer_id, state, score, feedback, resubmit_until)
        VALUES (submitted.institution_id, target, {user}, decision, marks, message, reopen_until);
        RETURN 'ok';
    END $$""")
    for function in ("review_queue(uuid)", "review_file(uuid)", "record_assignment_review(uuid, text, integer, text, timestamptz)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    raise RuntimeError("This migration owns saved assessment data and has no destructive downgrade.")
