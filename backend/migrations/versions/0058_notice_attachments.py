"""Keep notice PDFs immutable and apply existing announcement visibility to downloads."""

from alembic import op

revision = "0058_notice_attachments"
down_revision = "0057_applicant_communications"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "publish_notice_with_pdf(uuid,text,uuid,text,text,timestamptz,bytea,boolean)",
    "staff_notice_pdf(uuid,boolean)",
    "student_notice_pdf(uuid)",
    "audit_admissions_download(uuid,uuid,text)",
    "record_staff_sign_in_failure(text,boolean)",
    "staff_sign_in_failure_report()",
)


def upgrade():
    op.execute("""CREATE TABLE portal.notice_attachments (
      institution_id uuid NOT NULL, notice_id uuid NOT NULL, pdf bytea NOT NULL
        CHECK(octet_length(pdf) BETWEEN 8 AND 5242880),
      PRIMARY KEY(institution_id,notice_id),
      FOREIGN KEY(institution_id,notice_id) REFERENCES portal.student_announcements(institution_id,id)
    )""")
    op.execute("ALTER TABLE portal.notice_attachments ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY readable_notice_attachment ON portal.notice_attachments FOR SELECT TO portal_app
      USING (EXISTS (SELECT 1 FROM portal.student_announcements a
        WHERE (a.institution_id,a.id)=(notice_attachments.institution_id,notice_attachments.notice_id)))""")
    op.execute("GRANT SELECT(institution_id,notice_id) ON portal.notice_attachments TO portal_app")
    op.execute("""CREATE TABLE portal.student_notice_downloads (
      institution_id uuid NOT NULL, notice_id uuid NOT NULL, student_user_id uuid NOT NULL,
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), downloaded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      FOREIGN KEY(institution_id,notice_id) REFERENCES portal.notice_attachments,
      FOREIGN KEY(institution_id,student_user_id) REFERENCES portal.students(institution_id,user_id)
    )""")
    op.execute("ALTER TABLE portal.student_notice_downloads ENABLE ROW LEVEL SECURITY")

    op.execute("""CREATE FUNCTION portal.publish_notice_with_pdf(
      target uuid,audience_code text,scope_id uuid,subject text,message text,schedule timestamptz,document bytea,approval boolean
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; existed boolean; outcome text; prior bytea;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||target::text,0));
      SELECT EXISTS(SELECT 1 FROM portal.student_announcements WHERE (institution_id,id)=(me.institution_id,target))
        INTO existed;
      IF approval THEN
        outcome:=portal.request_staff_approval(target,'institution_notice',NULL,subject,message,schedule);
      ELSE
        outcome:=portal.send_targeted_notice(target,audience_code,scope_id,subject,message,schedule);
      END IF;
      IF outcome<>'ok' THEN RETURN outcome; END IF;
      IF existed THEN
        SELECT n.pdf INTO prior FROM portal.notice_attachments n
          WHERE (n.institution_id,n.notice_id)=(me.institution_id,target);
        IF prior IS DISTINCT FROM document THEN RETURN 'conflict'; END IF;
      ELSIF document IS NOT NULL THEN
        INSERT INTO portal.notice_attachments VALUES(me.institution_id,target,document);
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'communications','attach_notice_pdf',target,'attached');
      END IF;
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.staff_notice_pdf(target uuid,record_access boolean) RETURNS bytea
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; document bytea;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN NULL; END IF;
      SELECT p.pdf INTO document FROM portal.notice_attachments p
      JOIN portal.student_announcements n ON (n.institution_id,n.id)=(p.institution_id,p.notice_id)
      LEFT JOIN portal.staff_approvals a ON (a.institution_id,a.announcement_id)=(n.institution_id,n.id)
      WHERE (p.institution_id,p.notice_id)=(actor.institution_id,target) AND (
        actor.role='management' OR a.requester_binding=actor.binding_id AND a.requested_by=actor.user_id OR
        n.author_id=actor.user_id AND (
          actor.role='mentor' AND n.audience='mentees' OR
          actor.role IN ('professor','assistant_professor') AND n.audience='course' AND
            EXISTS(SELECT 1 FROM portal.assessment_courses() WHERE id=n.audience_target)));
      IF document IS NOT NULL AND record_access THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'communications','download_notice_pdf',
               target,'downloaded');
      END IF;
      RETURN document;
    END $$""")
    op.execute("""CREATE FUNCTION portal.student_notice_pdf(target uuid) RETURNS bytea
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid; document bytea;
    BEGIN
      IF NOT EXISTS(SELECT 1 FROM portal.students s JOIN portal.memberships m USING(institution_id,user_id)
        JOIN portal.users u ON u.id=s.user_id JOIN portal.institutions i ON i.id=s.institution_id
        WHERE (s.institution_id,s.user_id)=(campus,learner) AND m.active AND u.active AND i.active)
        THEN RETURN NULL; END IF;
      SELECT p.pdf INTO document FROM portal.notice_attachments p
      JOIN portal.student_announcements n ON (n.institution_id,n.id)=(p.institution_id,p.notice_id)
      WHERE (p.institution_id,p.notice_id)=(campus,target) AND n.published_at<=statement_timestamp()
        AND (n.offering_id IS NULL OR EXISTS(SELECT 1 FROM portal.enrollments e
          JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
          WHERE (e.institution_id,e.user_id,e.offering_id)=(campus,learner,n.offering_id) AND o.published))
        AND (n.audience IS NULL OR EXISTS(SELECT 1 FROM portal.notifications x
          WHERE (x.institution_id,x.user_id,x.event_key,x.record_id)=(campus,learner,target,target)
            AND x.kind='announcement_published' AND x.created_at<=statement_timestamp()));
      IF document IS NOT NULL THEN
        INSERT INTO portal.student_notice_downloads(institution_id,notice_id,student_user_id) VALUES(campus,target,learner);
      END IF;
      RETURN document;
    END $$""")
    op.execute("""CREATE FUNCTION portal.audit_admissions_download(application uuid, document uuid, artifact text)
      RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      SELECT me.institution_id,me.user_id,me.binding_id,me.role,'admissions','download_protected_file',
        coalesce(document,application),artifact
      FROM portal.staff_actor() me JOIN portal.admissions a USING(institution_id)
      WHERE a.id=application AND (me.role='management' OR (me.role='admissions' AND a.counselor_id=me.user_id))
        AND (artifact='interview_calendar' AND document IS NULL
          AND EXISTS(SELECT 1 FROM portal.admission_interview(application))
          OR artifact='application_document' AND document IS NOT NULL AND EXISTS(
            SELECT 1 FROM portal.admission_documents d
            WHERE (d.institution_id,d.admission_id,d.id)=(me.institution_id,application,document)))
    $$""")
    op.execute("""CREATE TABLE portal.staff_sign_in_failures (
      institution_id uuid NOT NULL REFERENCES portal.institutions,
      failure_day date NOT NULL, attempts bigint NOT NULL CHECK(attempts>0),
      PRIMARY KEY(institution_id,failure_day)
    )""")
    op.execute("ALTER TABLE portal.staff_sign_in_failures ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.record_staff_sign_in_failure(slug_value text,allow_demo boolean) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_sign_in_failures(institution_id,failure_day,attempts)
      SELECT i.id,(statement_timestamp() AT TIME ZONE 'UTC')::date,1
      FROM portal.institutions i WHERE i.slug=slug_value AND i.active AND (allow_demo OR NOT i.demo_only)
      ON CONFLICT(institution_id,failure_day) DO UPDATE
        SET attempts=staff_sign_in_failures.attempts+1
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_sign_in_failure_report()
      RETURNS TABLE(failure_day date,attempts bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT f.failure_day,f.attempts FROM portal.staff_actor() me
      JOIN portal.staff_sign_in_failures f USING(institution_id)
      WHERE me.role='management' AND f.failure_day >= (statement_timestamp() AT TIME ZONE 'UTC')::date-29
      ORDER BY f.failure_day DESC
    $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.notice_attachments) OR EXISTS(SELECT 1 FROM portal.staff_sign_in_failures)
      THEN RAISE EXCEPTION 'Preserve notice attachments and downloads before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.student_notice_downloads, portal.notice_attachments, portal.staff_sign_in_failures")
