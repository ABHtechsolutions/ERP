"""Collect eligible course teaching ratings and expose Management aggregates."""

from alembic import op

revision = "0073_teaching_feedback"
down_revision = "0072_staff_tasks"
branch_labels = None
depends_on = None

FUNCTIONS = ("student_teaching_feedback()", "submit_teaching_feedback(uuid,integer)", "management_teaching_feedback()")


def upgrade():
    op.execute("""CREATE TABLE portal.teaching_feedback (
      institution_id uuid NOT NULL, offering_id uuid NOT NULL, user_id uuid NOT NULL,
      rating integer NOT NULL CHECK (rating BETWEEN 1 AND 5),
      PRIMARY KEY(institution_id,offering_id,user_id),
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings,
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id)
    );
    ALTER TABLE portal.teaching_feedback ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.student_teaching_feedback()
      RETURNS TABLE(offering_id uuid,course text,term text,submitted boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.code||' · '||c.title,t.label,f.user_id IS NOT NULL
      FROM portal.enrollments e
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      LEFT JOIN portal.teaching_feedback f ON (f.institution_id,f.offering_id,f.user_id)=(e.institution_id,e.offering_id,e.user_id)
      WHERE (e.institution_id,e.user_id)=(nullif(current_setting('portal.institution_id',true),'')::uuid,
        nullif(current_setting('portal.user_id',true),'')::uuid) AND o.published
      ORDER BY t.label,c.code,o.id
    $$""")
    op.execute("""CREATE FUNCTION portal.submit_teaching_feedback(target uuid,score integer)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
              learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.student_teaching_feedback() WHERE offering_id=target)
          THEN RETURN 'missing'; END IF;
        INSERT INTO portal.teaching_feedback VALUES(campus,target,learner,score) ON CONFLICT DO NOTHING;
        IF FOUND OR EXISTS (SELECT 1 FROM portal.teaching_feedback
          WHERE (institution_id,offering_id,user_id,rating)=(campus,target,learner,score))
          THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$""")
    op.execute("""CREATE FUNCTION portal.management_teaching_feedback()
      RETURNS TABLE(offering_id uuid,course text,term text,responses bigint,mean_rating numeric)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.code||' · '||c.title,t.label,
        CASE WHEN count(f.rating)>=5 THEN count(f.rating) END,
        CASE WHEN count(f.rating)>=5 THEN round(avg(f.rating),2) END
      FROM portal.staff_actor() me JOIN portal.course_offerings o USING(institution_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      LEFT JOIN portal.teaching_feedback f ON (f.institution_id,f.offering_id)=(o.institution_id,o.id)
      WHERE me.role='management' AND o.published
      GROUP BY o.id,c.code,c.title,t.label ORDER BY t.label,c.code,o.id
    $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.teaching_feedback) THEN RAISE EXCEPTION 'Preserve teaching feedback before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.teaching_feedback")
