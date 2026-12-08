"""Publish tenant and course announcements with explicit approval."""

from alembic import op

revision = "0017_student_announcements"
down_revision = "0016_student_support"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.student_announcements (
        institution_id uuid NOT NULL REFERENCES portal.institutions, id uuid NOT NULL,
        author_id uuid NOT NULL, offering_id uuid,
        title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 180),
        body text NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 4000),
        submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        published_at timestamptz, decided_by uuid, decided_at timestamptz, decision_note text,
        PRIMARY KEY (institution_id,id),
        FOREIGN KEY (institution_id,author_id) REFERENCES portal.memberships (institution_id,user_id),
        FOREIGN KEY (institution_id,decided_by) REFERENCES portal.memberships (institution_id,user_id),
        FOREIGN KEY (institution_id,offering_id) REFERENCES portal.course_offerings (institution_id,id)
    )""")
    tenant = "nullif(current_setting('portal.institution_id', true), '')::uuid"
    actor = "nullif(current_setting('portal.user_id', true), '')::uuid"
    op.execute("ALTER TABLE portal.student_announcements ENABLE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY student_announcements ON portal.student_announcements FOR SELECT TO portal_app USING (
        institution_id = {tenant} AND published_at <= statement_timestamp()
        AND EXISTS (SELECT 1 FROM portal.students s WHERE s.institution_id = {tenant} AND s.user_id = {actor})
        AND (offering_id IS NULL OR EXISTS (
            SELECT 1 FROM portal.course_offerings o WHERE (o.institution_id,o.id) =
                (student_announcements.institution_id,student_announcements.offering_id)))
    )""")
    op.execute("GRANT SELECT ON portal.student_announcements TO portal_app")
    op.execute(f"""CREATE FUNCTION portal.create_student_announcement(target uuid, course uuid, subject text, message text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE campus uuid := {tenant};
    DECLARE author uuid := {actor};
    BEGIN
        IF NOT portal.service_access(campus,'announcements') THEN RETURN 'missing'; END IF;
        IF course IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM portal.assignment_reviewers r JOIN portal.course_offerings o
            ON (o.institution_id,o.id) = (r.institution_id,r.offering_id)
            WHERE r.institution_id = campus AND r.user_id = author AND r.offering_id = course AND o.published
        ) THEN RETURN 'missing'; END IF;
        INSERT INTO portal.student_announcements (institution_id,id,author_id,offering_id,title,body,published_at)
        VALUES (campus,target,author,course,subject,message,CASE WHEN course IS NOT NULL THEN clock_timestamp() END)
        ON CONFLICT DO NOTHING;
        IF FOUND OR EXISTS (SELECT 1 FROM portal.student_announcements a
            WHERE a.institution_id = campus AND a.id = target AND a.author_id = author
              AND a.offering_id IS NOT DISTINCT FROM course AND a.title = subject AND a.body = message) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.pending_student_announcements()
        RETURNS TABLE(id uuid, title text, body text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT a.id,a.title,a.body FROM portal.student_announcements a WHERE a.institution_id = {tenant}
          AND portal.service_access(a.institution_id,'management') AND a.author_id <> {actor}
          AND a.offering_id IS NULL AND a.decided_at IS NULL
        ORDER BY a.submitted_at,a.id LIMIT 100
        $$""")
    op.execute(f"""CREATE FUNCTION portal.announcement_courses()
        RETURNS TABLE(id uuid,title text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
        SELECT o.id,c.title FROM portal.assignment_reviewers r JOIN portal.course_offerings o
            ON (o.institution_id,o.id) = (r.institution_id,r.offering_id) JOIN portal.courses c
            ON (c.institution_id,c.id) = (o.institution_id,o.course_id)
        WHERE r.institution_id = {tenant} AND r.user_id = {actor} AND o.published
            AND portal.service_access(r.institution_id,'announcements') ORDER BY c.title,o.id
        $$""")
    op.execute(f"""CREATE FUNCTION portal.decide_student_announcement(target uuid, approve boolean, note text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.student_announcements%ROWTYPE;
    BEGIN
        SELECT * INTO item FROM portal.student_announcements WHERE institution_id = {tenant} AND id = target
          AND offering_id IS NULL AND author_id <> {actor} AND portal.service_access(institution_id,'management') FOR UPDATE;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF item.decided_at IS NOT NULL THEN
            IF (item.published_at IS NOT NULL) = approve AND item.decided_by = {actor} AND item.decision_note = note
                THEN RETURN 'ok'; END IF;
            RETURN 'conflict';
        END IF;
        UPDATE portal.student_announcements SET decided_at = clock_timestamp(), decided_by = {actor}, decision_note = note,
            published_at = CASE WHEN approve THEN clock_timestamp() END
        WHERE institution_id = item.institution_id AND id = item.id;
        RETURN 'ok';
    END $$""")
    for name in ("create_student_announcement(uuid, uuid, text, text)", "pending_student_announcements()",
                 "announcement_courses()", "decide_student_announcement(uuid, boolean, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Published announcements and approval records must be preserved.")
