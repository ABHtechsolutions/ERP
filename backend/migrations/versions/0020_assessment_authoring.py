"""Delegate quiz authoring and enforce assignment policy in PostgreSQL."""

from alembic import op

revision = "0020_assessment_authoring"
down_revision = "0019_student_documents"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE portal.assignments
        ADD COLUMN attempt_limit integer CHECK (attempt_limit BETWEEN 1 AND 100),
        ADD COLUMN late_until timestamptz CHECK (late_until IS NULL OR late_until >= due_at)""")
    op.execute("""CREATE OR REPLACE FUNCTION portal.assignment_open(assignment uuid, due timestamptz)
        RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog AS $$
        SELECT CASE r.state
            WHEN 'Resubmit' THEN r.resubmit_until >= statement_timestamp()
            WHEN 'Under review' THEN false WHEN 'Graded' THEN false
            ELSE coalesce(a.late_until,due) >= statement_timestamp()
                AND (a.attempt_limit IS NULL OR coalesce(s.attempt_number,0) < a.attempt_limit)
        END
        FROM portal.assignments a
        LEFT JOIN LATERAL (
            SELECT receipt_id, attempt_number FROM portal.assignment_submissions s WHERE s.assignment_id = a.id
            ORDER BY attempt_number DESC LIMIT 1
        ) s ON true
        LEFT JOIN LATERAL (
            SELECT state,resubmit_until FROM portal.assignment_reviews
            WHERE (institution_id,receipt_id) = (a.institution_id,s.receipt_id) ORDER BY id DESC LIMIT 1
        ) r ON true
        WHERE a.id = assignment
        $$""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    op.execute(f"""CREATE FUNCTION portal.assessment_courses()
        RETURNS TABLE(id uuid, title text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT o.id,c.title FROM portal.assignment_reviewers r JOIN portal.course_offerings o
          ON (o.institution_id,o.id) = (r.institution_id,r.offering_id)
        JOIN portal.courses c ON (c.institution_id,c.id) = (o.institution_id,o.course_id)
        WHERE r.institution_id = {tenant} AND r.user_id = {actor} AND o.published ORDER BY c.title,o.id
        $$""")
    op.execute(f"""CREATE FUNCTION portal.authored_quizzes()
        RETURNS TABLE(id uuid, offering_id uuid, title text, due_at timestamptz, duration_minutes integer,
            attempt_limit integer, published boolean, questions jsonb)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT q.id,q.offering_id,q.title,q.due_at,q.duration_minutes,q.attempt_limit,q.published,
          coalesce((SELECT jsonb_agg(jsonb_build_object('prompt', item.prompt, 'choices', item.choices, 'answer', item.answer)
              ORDER BY item.position) FROM portal.quiz_questions item
              WHERE (item.institution_id,item.offering_id,item.quiz_id) = (q.institution_id,q.offering_id,q.id)), '[]')
        FROM portal.quizzes q JOIN portal.assignment_reviewers r USING (institution_id,offering_id)
        WHERE q.institution_id = {tenant} AND r.user_id = {actor} ORDER BY q.due_at DESC,q.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.save_authored_quiz(target uuid, course uuid, name text, due timestamptz,
        duration integer, attempts integer, items jsonb) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE campus uuid := {tenant};
    DECLARE existing portal.quizzes%ROWTYPE;
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.assessment_courses() WHERE id = course) THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('author-quiz:' || campus || ':' || target, 0));
        SELECT * INTO existing FROM portal.quizzes WHERE institution_id = campus AND id = target FOR UPDATE;
        IF FOUND AND (existing.published OR existing.offering_id <> course)
          THEN RETURN 'closed'; END IF;
        INSERT INTO portal.quizzes (institution_id,offering_id,id,code,title,due_at,duration_minutes,attempt_limit)
        VALUES (campus,course,target,target::text,name,due,duration,attempts)
        ON CONFLICT (institution_id,id) DO UPDATE SET title = EXCLUDED.title,
            due_at = EXCLUDED.due_at, duration_minutes = EXCLUDED.duration_minutes, attempt_limit = EXCLUDED.attempt_limit;
        DELETE FROM portal.quiz_questions WHERE institution_id = campus AND quiz_id = target;
        INSERT INTO portal.quiz_questions (institution_id,offering_id,quiz_id,position,prompt,choices,answer)
        SELECT campus,course,target,j.position,j.item->>'prompt',
          ARRAY(SELECT jsonb_array_elements_text(j.item->'choices')), (j.item->>'answer')::integer
        FROM jsonb_array_elements(items) WITH ORDINALITY AS j(item,position);
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.publish_authored_quiz(target uuid)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.quizzes%ROWTYPE;
    BEGIN
        SELECT q.* INTO item FROM portal.quizzes q JOIN portal.assessment_courses() c ON c.id = q.offering_id
        WHERE q.institution_id = {tenant} AND q.id = target FOR UPDATE OF q;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.published THEN RETURN 'ok'; END IF;
        IF item.due_at <= statement_timestamp() OR NOT EXISTS (
            SELECT 1 FROM portal.quiz_questions WHERE institution_id = item.institution_id AND quiz_id = item.id
        ) THEN RETURN 'invalid'; END IF;
        UPDATE portal.quizzes SET published = true WHERE institution_id = item.institution_id AND id = target;
        RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.assignment_policy_rows()
        RETURNS TABLE(id uuid, title text, due_at timestamptz, attempt_limit integer, late_until timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT a.id,a.title,a.due_at,a.attempt_limit,a.late_until
        FROM portal.assignments a JOIN portal.assessment_courses() c ON c.id = a.offering_id
        WHERE a.institution_id = {tenant} ORDER BY a.due_at DESC,a.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.set_assignment_policy(target uuid, attempts integer, late timestamptz)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE original timestamptz;
    BEGIN
        SELECT a.due_at INTO original FROM portal.assignments a JOIN portal.assessment_courses() c ON c.id = a.offering_id
        WHERE a.institution_id = {tenant} AND a.id = target FOR UPDATE OF a;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF late < original OR attempts NOT BETWEEN 1 AND 100 THEN RETURN 'invalid'; END IF;
        UPDATE portal.assignments SET attempt_limit = attempts, late_until = late WHERE institution_id = {tenant} AND id = target;
        RETURN 'ok';
    END $$""")
    for name in ("assessment_courses()", "authored_quizzes()", "save_authored_quiz(uuid, uuid, text, timestamptz, integer, integer, jsonb)",
                 "publish_authored_quiz(uuid)", "assignment_policy_rows()", "set_assignment_policy(uuid, integer, timestamptz)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Published assessments and assignment policies must be preserved.")
