"""Publish custom multi-question faculty surveys without altering earlier surveys."""

from alembic import op

revision = "0075_faculty_templates"
down_revision = "0074_faculty_surveys"
branch_labels = None
depends_on = None

FUNCTIONS = ("publish_faculty_template(uuid,uuid,uuid,text,text[],date)", "student_faculty_templates()",
             "submit_faculty_template(uuid,integer[])", "management_faculty_templates()")


def upgrade():
    op.execute("""CREATE TABLE portal.faculty_templates (
      institution_id uuid NOT NULL, id uuid NOT NULL, offering_id uuid NOT NULL, faculty_id uuid NOT NULL,
      title text NOT NULL, questions text[] NOT NULL CHECK(cardinality(questions) BETWEEN 1 AND 8),
      closes_on date NOT NULL, PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,offering_id) REFERENCES portal.course_offerings,
      FOREIGN KEY(institution_id,faculty_id) REFERENCES portal.staff_profiles
    );
    CREATE TABLE portal.faculty_template_answers (
      institution_id uuid NOT NULL, template_id uuid NOT NULL, learner_id uuid NOT NULL,
      ratings integer[] NOT NULL CHECK(cardinality(ratings) BETWEEN 1 AND 8
        AND array_position(ratings,NULL) IS NULL AND 1<=ALL(ratings) AND 5>=ALL(ratings)),
      PRIMARY KEY(institution_id,template_id,learner_id),
      FOREIGN KEY(institution_id,template_id) REFERENCES portal.faculty_templates,
      FOREIGN KEY(institution_id,learner_id) REFERENCES portal.students(institution_id,user_id)
    );
    ALTER TABLE portal.faculty_templates ENABLE ROW LEVEL SECURITY;
    ALTER TABLE portal.faculty_template_answers ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.publish_faculty_template(
      target uuid, offering uuid, instructor uuid, heading text, prompts text[], closes date
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; prior portal.faculty_templates%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||target::text,0));
        SELECT * INTO prior FROM portal.faculty_templates WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND THEN
          IF (prior.offering_id,prior.faculty_id,prior.title,prior.questions,prior.closes_on)
            IS NOT DISTINCT FROM (offering,instructor,heading,prompts,closes) THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF closes<CURRENT_DATE THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.faculty_templates
        SELECT me.institution_id,target,offering,instructor,heading,prompts,closes
        FROM portal.faculty_survey_allocations a JOIN portal.course_offerings o
          ON (o.institution_id,o.id)=(a.institution_id,a.offering_id)
        WHERE (a.institution_id,a.offering_id,a.faculty_id)=(me.institution_id,offering,instructor) AND o.published;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'feedback','publish_template',target,'published');
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.student_faculty_templates()
      RETURNS TABLE(id uuid,title text,course text,faculty text,questions text[],closes_on date,submitted boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT t.id,t.title,s.course,s.faculty,t.questions,t.closes_on,a.learner_id IS NOT NULL
      FROM portal.student_faculty_surveys() s JOIN portal.faculty_templates t
        ON (t.institution_id,t.offering_id,t.faculty_id)=
        (nullif(current_setting('portal.institution_id',true),'')::uuid,s.offering_id,s.faculty_id)
      LEFT JOIN portal.faculty_template_answers a ON (a.institution_id,a.template_id,a.learner_id)=
        (t.institution_id,t.id,nullif(current_setting('portal.user_id',true),'')::uuid)
      WHERE t.closes_on>=CURRENT_DATE OR a.learner_id IS NOT NULL
      ORDER BY t.closes_on,t.title,t.id
    $$""")
    op.execute("""CREATE FUNCTION portal.submit_faculty_template(target uuid, scores integer[])
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
              learner uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
              survey record; prior integer[];
      BEGIN
        SELECT * INTO survey FROM portal.student_faculty_templates() WHERE id=target;
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        SELECT ratings INTO prior FROM portal.faculty_template_answers
          WHERE (institution_id,template_id,learner_id)=(campus,target,learner);
        IF FOUND THEN
          IF prior=scores THEN RETURN 'ok'; END IF;
          RETURN 'conflict';
        END IF;
        IF survey.closes_on<CURRENT_DATE THEN RETURN 'missing'; END IF;
        IF cardinality(scores)<>cardinality(survey.questions) THEN RETURN 'invalid'; END IF;
        INSERT INTO portal.faculty_template_answers VALUES(campus,target,learner,scores) ON CONFLICT DO NOTHING;
        IF FOUND OR EXISTS(SELECT 1 FROM portal.faculty_template_answers
          WHERE (institution_id,template_id,learner_id,ratings)=(campus,target,learner,scores))
          THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$""")
    op.execute("""CREATE FUNCTION portal.management_faculty_templates()
      RETURNS TABLE(id uuid,title text,course text,faculty text,questions text[],closes_on date,responses bigint,averages numeric[])
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT t.id,t.title,c.code||' · '||c.title,p.full_name,t.questions,t.closes_on,
        CASE WHEN totals.responses>=5 THEN totals.responses END,
        CASE WHEN totals.responses>=5 THEN ARRAY(
          SELECT round(avg(a.ratings[q.pos]),2) FROM generate_subscripts(t.questions,1) AS q(pos)
          JOIN portal.faculty_template_answers a ON (a.institution_id,a.template_id)=(t.institution_id,t.id)
          GROUP BY q.pos ORDER BY q.pos
        ) END
      FROM portal.staff_actor() me JOIN portal.faculty_templates t USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(t.institution_id,t.faculty_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(t.institution_id,t.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      CROSS JOIN LATERAL (SELECT count(*) AS responses FROM portal.faculty_template_answers a
                         WHERE (a.institution_id,a.template_id)=(t.institution_id,t.id)) totals
      WHERE me.role='management' ORDER BY t.closes_on DESC,t.id
    $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM portal.faculty_templates) THEN RAISE EXCEPTION 'Preserve faculty survey templates before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.faculty_template_answers, portal.faculty_templates")
