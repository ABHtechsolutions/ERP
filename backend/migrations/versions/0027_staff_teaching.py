"""Apply active Staff allocations to the existing teaching services and record their actions."""

from alembic import op

revision = "0027_staff_teaching"
down_revision = "0026_staff_approvals"
branch_labels = None
depends_on = None

TENANT = "nullif(current_setting('portal.institution_id',true),'')::uuid"
USER = "nullif(current_setting('portal.user_id',true),'')::uuid"
LEGACY = "nullif(current_setting('portal.staff_session',true),'') IS NULL"

LEGACY_COURSES = f"""
    SELECT o.id,c.title FROM portal.assignment_reviewers r JOIN portal.course_offerings o
      ON (o.institution_id,o.id)=(r.institution_id,r.offering_id)
    JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
    WHERE r.institution_id={TENANT} AND r.user_id={USER} AND o.published
"""

TRIGGERS = (
    ("assignments", "UPDATE", "id", "published", "assignment"),
    ("assignment_reviews", "INSERT", "receipt_id", "state", "assessment_review"),
    ("quizzes", "UPDATE", "id", "published", "quiz"),
    ("attendance_marks", "INSERT OR UPDATE", "session_id", "status", "attendance_mark"),
    ("class_sessions", "UPDATE OF attendance_published_at", "id", "attendance_published_at", "attendance_publication"),
    ("support_events", "INSERT", "ticket_id", "action", "support"),
)


def assessment_courses(body):
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.assessment_courses()
      RETURNS TABLE(id uuid,title text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT id,title FROM ({body}) courses ORDER BY title,id
      $$""")


def review_queue(scopes):
    op.execute(f"""CREATE OR REPLACE FUNCTION portal.review_queue(target uuid DEFAULT NULL)
      RETURNS TABLE(receipt_id uuid,title text,student text,filename text,comment text,
                    maximum_marks integer,status text,score integer,feedback text,resubmit_until timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.receipt_id,a.title,st.full_name,s.filename,s.comment,a.maximum_marks,
             coalesce(result.state,'Submitted'),result.score,result.feedback,result.resubmit_until
      FROM ({scopes}) ar
      JOIN portal.assignments a USING(institution_id,offering_id)
      JOIN portal.assignment_submissions s ON (s.institution_id,s.offering_id,s.assignment_id)=
           (a.institution_id,a.offering_id,a.id)
      JOIN portal.students st ON (st.institution_id,st.user_id)=(s.institution_id,s.user_id)
      LEFT JOIN LATERAL (
          SELECT state,score,feedback,resubmit_until FROM portal.assignment_reviews r
          WHERE (r.institution_id,r.receipt_id)=(s.institution_id,s.receipt_id) ORDER BY id DESC LIMIT 1
      ) result ON true
      WHERE ar.user_id<>s.user_id AND a.published AND (target IS NULL OR target=s.receipt_id)
        AND NOT EXISTS (SELECT 1 FROM portal.assignment_submissions next
            WHERE (next.institution_id,next.offering_id,next.assignment_id,next.user_id)=
                 (s.institution_id,s.offering_id,s.assignment_id,s.user_id) AND next.attempt_number>s.attempt_number)
      ORDER BY s.submitted_at DESC,s.receipt_id LIMIT 100
      $$""")


def upgrade():
    assessment_courses(f"""{LEGACY_COURSES} AND {LEGACY}
      UNION ALL
      SELECT o.id,c.title FROM portal.staff_actor() me
      JOIN portal.staff_offering_scope x ON (x.institution_id,x.user_id,x.binding_id)
        =(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      WHERE me.role IN ('professor','assistant_professor') AND o.published
    """)
    review_queue(f"""
      SELECT institution_id,offering_id,user_id FROM portal.assignment_reviewers
      WHERE institution_id={TENANT} AND user_id={USER} AND {LEGACY}
      UNION ALL
      SELECT me.institution_id,c.id,me.user_id FROM portal.staff_actor() me CROSS JOIN portal.assessment_courses() c
      WHERE me.role IN ('professor','assistant_professor')
    """)
    op.execute("""CREATE FUNCTION portal.audit_staff_domain() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; before_value text; after_value text; target uuid;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND OR NEW.institution_id<>me.institution_id THEN RETURN NEW; END IF;
      IF TG_OP='UPDATE' THEN before_value := to_jsonb(OLD)->>TG_ARGV[1]; END IF;
      after_value := to_jsonb(NEW)->>TG_ARGV[1];
      IF TG_TABLE_NAME='class_sessions' AND after_value IS NOT DISTINCT FROM before_value THEN RETURN NEW; END IF;
      target := (to_jsonb(NEW)->>TG_ARGV[0])::uuid;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,
                                           record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,TG_ARGV[2],lower(TG_OP),
             target,before_value,after_value);
      RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.audit_staff_domain() FROM PUBLIC")
    for table, verb, id_col, state_col, module in TRIGGERS:
        op.execute(f"""CREATE TRIGGER staff_domain_audit AFTER {verb} ON portal.{table}
            FOR EACH ROW EXECUTE FUNCTION portal.audit_staff_domain('{id_col}','{state_col}','{module}')""")
    op.execute("""CREATE FUNCTION portal.audit_staff_submission_download(target uuid) RETURNS void
      LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id)
      SELECT me.institution_id,me.user_id,me.binding_id,me.role,'assessment_review','download',target
      FROM portal.staff_actor() me WHERE EXISTS (SELECT 1 FROM portal.review_queue(target))
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.audit_staff_submission_download(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.audit_staff_submission_download(uuid) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.audit_staff_submission_download(uuid)")
    for table, *_ in TRIGGERS:
        op.execute(f"DROP TRIGGER staff_domain_audit ON portal.{table}")
    op.execute("DROP FUNCTION portal.audit_staff_domain()")
    assessment_courses(LEGACY_COURSES)
    review_queue(f"""SELECT institution_id,offering_id,user_id FROM portal.assignment_reviewers
                     WHERE institution_id={TENANT} AND user_id={USER}""")
