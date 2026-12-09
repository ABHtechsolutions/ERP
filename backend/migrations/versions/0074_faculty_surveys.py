"""Collect faculty ratings for allocated instructors in published courses."""

from alembic import op

revision = "0074_faculty_surveys"
down_revision = "0073_teaching_feedback"
branch_labels = None
depends_on = None

FUNCTIONS = ("student_faculty_surveys()", "submit_faculty_survey(uuid,uuid,integer)", "management_faculty_surveys()")


def upgrade():
    op.execute("""CREATE TABLE portal.faculty_ratings (
      institution_id uuid NOT NULL, offering_id uuid NOT NULL, faculty_id uuid NOT NULL,
      learner_id uuid NOT NULL, rating integer NOT NULL CHECK (rating BETWEEN 1 AND 5),
      PRIMARY KEY(institution_id,offering_id,faculty_id,learner_id),
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings,
      FOREIGN KEY(institution_id,faculty_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,learner_id) REFERENCES portal.students(institution_id,user_id)
    );
    ALTER TABLE portal.faculty_ratings ENABLE ROW LEVEL SECURITY;
    CREATE VIEW portal.faculty_survey_allocations AS
      SELECT DISTINCT x.institution_id,x.offering_id,x.user_id AS faculty_id,p.full_name AS faculty
      FROM portal.staff_offering_scope x
      JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(x.institution_id,x.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(x.institution_id,x.user_id)
      JOIN portal.users u ON u.id=x.user_id
      WHERE b.role IN ('professor','assistant_professor') AND b.active AND p.active AND m.active AND u.active;
    """)
    op.execute("""CREATE FUNCTION portal.student_faculty_surveys()
      RETURNS TABLE(offering_id uuid,faculty_id uuid,faculty text,course text,term text,submitted boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT t.offering_id,a.faculty_id,a.faculty,t.course,t.term,r.learner_id IS NOT NULL
      FROM portal.student_teaching_feedback() t
      JOIN portal.faculty_survey_allocations a ON a.offering_id=t.offering_id
        AND a.institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid
      LEFT JOIN portal.faculty_ratings r ON (r.institution_id,r.offering_id,r.faculty_id,r.learner_id)=
        (a.institution_id,a.offering_id,a.faculty_id,nullif(current_setting('portal.user_id',true),'')::uuid)
      ORDER BY t.term,t.course,a.faculty,a.faculty_id
    $$""")
    op.execute("""CREATE FUNCTION portal.submit_faculty_survey(offering uuid,instructor uuid,score integer)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
              learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.student_faculty_surveys()
          WHERE (offering_id,faculty_id)=(offering,instructor)) THEN RETURN 'missing'; END IF;
        INSERT INTO portal.faculty_ratings VALUES(campus,offering,instructor,learner,score) ON CONFLICT DO NOTHING;
        IF FOUND OR EXISTS(SELECT 1 FROM portal.faculty_ratings
          WHERE (institution_id,offering_id,faculty_id,learner_id,rating)=(campus,offering,instructor,learner,score))
          THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$""")
    op.execute("""CREATE FUNCTION portal.management_faculty_surveys()
      RETURNS TABLE(offering_id uuid,faculty_id uuid,faculty text,course text,term text,responses bigint,mean_rating numeric)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH reviewable AS (
        SELECT * FROM portal.faculty_survey_allocations
        UNION
        SELECT DISTINCT f.institution_id,f.offering_id,f.faculty_id,p.full_name
        FROM portal.faculty_ratings f JOIN portal.staff_profiles p
          ON (p.institution_id,p.user_id)=(f.institution_id,f.faculty_id)
      )
      SELECT o.id,a.faculty_id,a.faculty,c.code||' · '||c.title,t.label,
        CASE WHEN count(r.rating)>=5 THEN count(r.rating) END,
        CASE WHEN count(r.rating)>=5 THEN round(avg(r.rating),2) END
      FROM portal.staff_actor() me JOIN reviewable a USING(institution_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(a.institution_id,a.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      LEFT JOIN portal.faculty_ratings r ON (r.institution_id,r.offering_id,r.faculty_id)=
        (a.institution_id,a.offering_id,a.faculty_id)
      WHERE me.role='management' AND o.published
      GROUP BY o.id,a.faculty_id,a.faculty,c.code,c.title,t.label ORDER BY t.label,c.code,a.faculty,a.faculty_id
    $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.faculty_ratings) THEN RAISE EXCEPTION 'Preserve faculty surveys before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP VIEW portal.faculty_survey_allocations")
    op.execute("DROP TABLE portal.faculty_ratings")
