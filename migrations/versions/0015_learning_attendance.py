"""Add course filters, lesson media and an auditable attendance correction."""

from alembic import op

revision = "0015_learning_attendance"
down_revision = "0014_revaluation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE portal.course_offerings ADD COLUMN elective boolean NOT NULL DEFAULT false")
    op.execute("""ALTER TABLE portal.lessons ADD COLUMN media_type text CHECK (media_type IN ('video','pdf','presentation')),
        ADD COLUMN media_url text,
        ADD CHECK ((media_type IS NULL AND media_url IS NULL) OR
            (media_type IS NOT NULL AND media_url IS NOT NULL AND media_url ~ '^https://[^[:space:]]+$'))""")
    op.execute("""CREATE TABLE portal.attendance_corrections (
        institution_id uuid NOT NULL, id uuid NOT NULL, offering_id uuid NOT NULL,
        session_id uuid NOT NULL, student_id uuid NOT NULL, corrected_by uuid NOT NULL,
        reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
        before_data jsonb NOT NULL, after_data jsonb NOT NULL,
        corrected_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (institution_id, id),
        FOREIGN KEY (institution_id, offering_id, session_id, student_id)
            REFERENCES portal.attendance_marks (institution_id, offering_id, session_id, user_id),
        FOREIGN KEY (institution_id, corrected_by) REFERENCES portal.memberships (institution_id, user_id)
    )""")
    op.execute("ALTER TABLE portal.attendance_corrections ENABLE ROW LEVEL SECURITY")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    op.execute(f"""CREATE FUNCTION portal.attendance_review_queue()
        RETURNS TABLE(session_id uuid, student_id uuid, student text, course text, starts_at timestamptz,
                      status text, credit numeric)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT m.session_id, m.user_id, s.full_name, c.title, e.starts_at, m.status, m.credit
        FROM portal.attendance_marks m
        JOIN portal.class_sessions e USING (institution_id, offering_id)
        JOIN portal.students s ON (s.institution_id, s.user_id) = (m.institution_id, m.user_id)
        JOIN portal.course_offerings o ON (o.institution_id, o.id) = (m.institution_id,m.offering_id)
        JOIN portal.courses c ON (c.institution_id,c.id) = (o.institution_id,o.course_id)
        WHERE m.institution_id = {tenant} AND e.id = m.session_id AND e.published
          AND e.attendance_published_at IS NOT NULL
          AND m.user_id <> {actor} AND portal.service_access(m.institution_id, 'attendance')
        ORDER BY e.starts_at DESC, m.session_id, m.user_id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.correct_attendance(operation uuid, session uuid, student uuid,
                 new_status text, new_credit numeric, note text) RETURNS text
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE mark portal.attendance_marks%ROWTYPE;
    DECLARE past portal.attendance_corrections%ROWTYPE;
    DECLARE after_state jsonb;
    BEGIN
        SELECT m.* INTO mark FROM portal.attendance_marks m
        JOIN portal.class_sessions s ON (s.institution_id,s.offering_id,s.id) =
            (m.institution_id,m.offering_id,m.session_id)
        WHERE m.institution_id = {tenant} AND portal.service_access(m.institution_id, 'attendance')
          AND m.session_id = session AND m.user_id = student AND m.user_id <> {actor}
          AND s.published AND s.attendance_published_at IS NOT NULL
        FOR UPDATE OF m;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        after_state := jsonb_build_object('status', new_status, 'credit', new_credit, 'remarks', note);
        SELECT * INTO past FROM portal.attendance_corrections WHERE institution_id = mark.institution_id AND id = operation;
        IF FOUND THEN
            IF past.session_id = session AND past.student_id = student AND past.corrected_by = {actor}
              AND past.after_data = after_state THEN RETURN 'ok'; END IF;
            RETURN 'conflict';
        END IF;
        INSERT INTO portal.attendance_corrections (institution_id,id,offering_id,session_id,student_id,corrected_by,
            reason,before_data,after_data)
        VALUES (mark.institution_id,operation,mark.offering_id,session,student,{actor},note,
            jsonb_build_object('status',mark.status,'credit',mark.credit,'remarks',mark.remarks),after_state)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        UPDATE portal.attendance_marks SET status = new_status, credit = new_credit, remarks = note
        WHERE (institution_id,offering_id,session_id,user_id) =
            (mark.institution_id,mark.offering_id,mark.session_id,mark.user_id);
        RETURN 'ok';
    END $$""")
    for name in ("attendance_review_queue()", "correct_attendance(uuid, uuid, uuid, text, numeric, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Attendance correction history must be preserved.")
