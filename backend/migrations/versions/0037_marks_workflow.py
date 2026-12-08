"""Scope marks entry and review to existing result records and publication approvals."""

from alembic import op

revision = "0037_marks_workflow"
down_revision = "0036_finance_operations"
branch_labels = None
depends_on = None

FUNCTIONS = ("mark_candidates()", "mark_scope()", "mark_queue()", "open_marks(uuid,uuid,uuid,numeric)",
             "change_mark(uuid,uuid,text,numeric,numeric,text)", "check_marks_release(uuid)")


def upgrade():
    op.execute("""ALTER TABLE portal.term_result_lines
      ADD COLUMN mark_state text NOT NULL DEFAULT 'legacy' CHECK(mark_state IN
        ('legacy','unconfigured','draft','submitted','reviewed','ready')),
      ADD COLUMN internal_limit numeric(8,2) CHECK(internal_limit>0),
      ADD COLUMN external_limit numeric(8,2) CHECK(external_limit>0),
      ADD COLUMN entered_by uuid, ADD COLUMN reviewed_by uuid,
      ADD FOREIGN KEY(institution_id,entered_by) REFERENCES portal.memberships,
      ADD FOREIGN KEY(institution_id,reviewed_by) REFERENCES portal.memberships,
      ADD CHECK(reviewed_by IS NULL OR reviewed_by<>entered_by),
      ADD CHECK(internal_limit IS NULL OR internal_marks<=internal_limit),
      ADD CHECK(external_limit IS NULL OR external_marks<=external_limit)""")
    op.execute("""REVOKE SELECT ON portal.term_result_lines FROM portal_app;
      GRANT SELECT(institution_id,result_id,user_id,semester_id,offering_id,course_code,course_title,
                   internal_marks,external_marks,total_marks,grade) ON portal.term_result_lines TO portal_app""")
    op.execute("""CREATE FUNCTION portal.mark_scope()
      RETURNS TABLE(institution_id uuid,offering_id uuid)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT me.institution_id,o.id FROM portal.staff_actor() me
      JOIN portal.course_offerings o USING(institution_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      WHERE o.published AND (
        (me.role IN ('professor','assistant_professor') AND EXISTS(
          SELECT 1 FROM portal.staff_offering_scope x
          WHERE (x.institution_id,x.user_id,x.binding_id,x.offering_id)=(me.institution_id,me.user_id,me.binding_id,o.id)))
        OR (me.role IN ('hod','exam_cell') AND EXISTS(
          SELECT 1 FROM portal.staff_department_scope x
          WHERE (x.institution_id,x.user_id,x.binding_id,x.department_id)=(me.institution_id,me.user_id,me.binding_id,c.department_id))))
      $$""")
    op.execute("""CREATE FUNCTION portal.mark_candidates()
      RETURNS TABLE(student_id uuid,student text,roll_number text,semester_id uuid,semester text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT DISTINCT s.id,s.full_name,s.roll_number,o.semester_id,t.label
      FROM portal.staff_actor() me JOIN portal.students s USING(institution_id)
      JOIN portal.enrollments e ON (e.institution_id,e.user_id)=(s.institution_id,s.user_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      WHERE me.role='exam_cell' AND s.user_id<>me.user_id AND o.published
      AND NOT EXISTS (
        SELECT 1 FROM portal.enrollments other JOIN portal.course_offerings co
          ON (co.institution_id,co.id)=(other.institution_id,other.offering_id)
        WHERE (other.institution_id,other.user_id,co.semester_id)=(s.institution_id,s.user_id,o.semester_id)
          AND co.published AND NOT EXISTS(SELECT 1 FROM portal.mark_scope() sc WHERE sc.offering_id=co.id))
      ORDER BY s.full_name,s.id,o.semester_id
      $$""")
    op.execute("""CREATE FUNCTION portal.mark_queue()
      RETURNS TABLE(result_id uuid,offering_id uuid,course_title text,student text,roll_number text,semester text,
        version integer,mark_state text,internal_limit numeric,external_limit numeric,internal_marks numeric,
        external_marks numeric,grade text,published boolean,locked boolean,reviewable boolean,ready_to_request boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.id,l.offering_id,l.course_title,s.full_name,s.roll_number,t.label,r.version,l.mark_state,
        l.internal_limit,l.external_limit,l.internal_marks,l.external_marks,l.grade,r.published_at IS NOT NULL,
        EXISTS(SELECT 1 FROM portal.staff_approvals a WHERE (a.institution_id,a.result_id)=(r.institution_id,r.id)
               AND a.status='pending'),l.mark_state='submitted' AND me.role IN ('hod','exam_cell') AND l.entered_by<>me.user_id,
        me.role='exam_cell' AND NOT EXISTS (SELECT 1 FROM portal.term_result_lines all_lines
          WHERE (all_lines.institution_id,all_lines.result_id)=(r.institution_id,r.id) AND
            (all_lines.mark_state<>'ready' OR NOT EXISTS (
              SELECT 1 FROM portal.mark_scope() sc WHERE sc.offering_id=all_lines.offering_id)))
      FROM portal.staff_actor() me JOIN portal.term_results r USING(institution_id)
      JOIN portal.term_result_lines l ON (l.institution_id,l.result_id)=(r.institution_id,r.id)
      JOIN portal.mark_scope() sc ON (sc.institution_id,sc.offering_id)=(l.institution_id,l.offering_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(r.institution_id,r.user_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(r.institution_id,r.semester_id)
      WHERE l.mark_state<>'legacy' AND r.user_id<>me.user_id
      ORDER BY (r.published_at IS NULL) DESC,s.full_name,r.version DESC,r.id,l.course_title LIMIT 350
      $$""")
    op.execute("""CREATE FUNCTION portal.open_marks(target uuid, learner uuid, term_id uuid, scale numeric)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; pupil uuid; next_version integer; previous portal.term_results%ROWTYPE;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='exam_cell';
      IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM portal.mark_candidates() c
                                  WHERE (c.student_id,c.semester_id)=(learner,term_id)) THEN RETURN 'missing'; END IF;
      SELECT user_id INTO pupil FROM portal.students WHERE (institution_id,id)=(me.institution_id,learner);
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||pupil::text||term_id::text||'marks',0));
      SELECT * INTO previous FROM portal.term_results WHERE (institution_id,id)=(me.institution_id,target);
      IF FOUND THEN
        IF (previous.user_id,previous.semester_id,previous.gpa_scale)=(pupil,term_id,scale)
           AND EXISTS(SELECT 1 FROM portal.term_result_lines l WHERE (l.institution_id,l.result_id)=(me.institution_id,target)
                      AND l.mark_state<>'legacy') THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF EXISTS (SELECT 1 FROM portal.term_results r WHERE
        (r.institution_id,r.user_id,r.semester_id)=(me.institution_id,pupil,term_id) AND r.published_at IS NULL)
      THEN RETURN 'conflict'; END IF;
      SELECT coalesce(max(r.version),0)+1 INTO next_version FROM portal.term_results r
        WHERE (r.institution_id,r.user_id,r.semester_id)=(me.institution_id,pupil,term_id);
      INSERT INTO portal.term_results(institution_id,id,user_id,semester_id,version,gpa_scale)
        VALUES(me.institution_id,target,pupil,term_id,next_version,scale)
        ON CONFLICT DO NOTHING;
      IF NOT FOUND THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.term_result_lines(institution_id,result_id,user_id,semester_id,offering_id,course_code,course_title,mark_state)
        SELECT e.institution_id,target,pupil,term_id,o.id,c.code,c.title,'unconfigured'
        FROM portal.enrollments e JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
        JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
        WHERE (e.institution_id,e.user_id,o.semester_id)=(me.institution_id,pupil,term_id) AND o.published;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'marks','open_draft',target,'draft');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.change_mark(target uuid, offering uuid, command text,
        first_value numeric, second_value numeric, detail text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; result portal.term_results%ROWTYPE; line portal.term_result_lines%ROWTYPE; before_state text;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor();
      IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM portal.mark_scope() sc WHERE sc.offering_id=offering)
      THEN RETURN 'missing'; END IF;
      SELECT * INTO result FROM portal.term_results WHERE (institution_id,id)=(me.institution_id,target)
        AND user_id<>me.user_id FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      SELECT * INTO line FROM portal.term_result_lines WHERE (institution_id,result_id,offering_id)=(me.institution_id,target,offering)
        AND mark_state<>'legacy' FOR UPDATE;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF result.published_at IS NOT NULL OR EXISTS (SELECT 1 FROM portal.staff_approvals a
         WHERE (a.institution_id,a.result_id)=(me.institution_id,target) AND a.status='pending')
      THEN RETURN 'conflict'; END IF;
      before_state:=line.mark_state;
      CASE command
      WHEN 'limits' THEN
        IF me.role<>'exam_cell' THEN RETURN 'missing'; END IF;
        IF line.mark_state='draft' AND (line.internal_limit,line.external_limit)=(first_value,second_value) THEN RETURN 'ok'; END IF;
        IF line.mark_state<>'unconfigured' THEN RETURN 'conflict'; END IF;
        IF first_value IS NULL OR second_value IS NULL OR first_value<=0 OR second_value<=0 THEN RETURN 'invalid'; END IF;
        line.internal_limit:=first_value; line.external_limit:=second_value; line.mark_state:='draft';
      WHEN 'submit' THEN
        IF me.role NOT IN ('professor','assistant_professor') THEN RETURN 'missing'; END IF;
        IF line.mark_state='submitted' AND line.entered_by=me.user_id AND line.internal_marks=first_value THEN RETURN 'ok'; END IF;
        IF line.mark_state<>'draft' THEN RETURN 'conflict'; END IF;
        IF first_value IS NULL OR first_value<0 OR first_value>line.internal_limit THEN RETURN 'invalid'; END IF;
        line.internal_marks:=first_value; line.entered_by:=me.user_id; line.mark_state:='submitted';
      WHEN 'accept','return' THEN
        IF me.role NOT IN ('hod','exam_cell') OR line.entered_by=me.user_id THEN RETURN 'missing'; END IF;
        IF command='accept' AND line.mark_state='reviewed' AND line.reviewed_by=me.user_id THEN RETURN 'ok'; END IF;
        IF line.mark_state<>'submitted' THEN RETURN 'conflict'; END IF;
        IF command='accept' THEN
          line.reviewed_by:=me.user_id; line.mark_state:='reviewed';
        ELSE
          line.internal_marks:=NULL; line.entered_by:=NULL; line.mark_state:='draft';
        END IF;
      WHEN 'finalize' THEN
        IF me.role<>'exam_cell' THEN RETURN 'missing'; END IF;
        IF line.mark_state NOT IN ('reviewed','ready') THEN RETURN 'conflict'; END IF;
        IF first_value IS NULL OR first_value<0 OR first_value>line.external_limit OR detail IS NULL OR btrim(detail)=''
        THEN RETURN 'invalid'; END IF;
        IF line.mark_state='ready' AND (line.external_marks,line.grade)=(first_value,detail) THEN RETURN 'ok'; END IF;
        line.external_marks:=first_value; line.total_marks:=line.internal_marks+first_value;
        line.grade:=detail; line.mark_state:='ready';
      ELSE RETURN 'invalid';
      END CASE;
      UPDATE portal.term_result_lines SET mark_state=line.mark_state,internal_limit=line.internal_limit,
        external_limit=line.external_limit,internal_marks=line.internal_marks,external_marks=line.external_marks,
        total_marks=line.total_marks,grade=line.grade,entered_by=line.entered_by,reviewed_by=line.reviewed_by
      WHERE (institution_id,result_id,offering_id)=(me.institution_id,target,offering);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'marks',command,target,before_state,line.mark_state);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.check_marks_release(target uuid)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='exam_cell';
      IF NOT FOUND THEN RETURN false; END IF;
      PERFORM 1 FROM portal.term_results WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF NOT FOUND THEN RETURN false; END IF;
      RETURN NOT EXISTS (SELECT 1 FROM portal.term_result_lines l
        WHERE (l.institution_id,l.result_id)=(me.institution_id,target) AND l.mark_state NOT IN ('legacy','ready'));
    END $$""")
    op.execute("""CREATE FUNCTION portal.protect_marks_release() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      IF NEW.published_at IS DISTINCT FROM OLD.published_at AND OLD.published_at IS NULL AND
        EXISTS (SELECT 1 FROM portal.term_result_lines l WHERE
          (l.institution_id,l.result_id)=(NEW.institution_id,NEW.id) AND l.mark_state NOT IN ('ready','legacy'))
      THEN RAISE EXCEPTION 'Marks workflow is not ready for publication' USING ERRCODE='23514'; END IF;
      RETURN NEW;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.protect_marks_release() FROM PUBLIC")
    op.execute("""CREATE TRIGGER protect_marks_release BEFORE UPDATE OF published_at ON portal.term_results
      FOR EACH ROW EXECUTE FUNCTION portal.protect_marks_release()""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.term_result_lines WHERE mark_state<>'legacy')
      THEN RAISE EXCEPTION 'Preserve marks workflow history before downgrading'; END IF; END $$""")
    op.execute("DROP TRIGGER protect_marks_release ON portal.term_results")
    op.execute("DROP FUNCTION portal.protect_marks_release()")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("""ALTER TABLE portal.term_result_lines DROP COLUMN mark_state,DROP COLUMN internal_limit,
      DROP COLUMN external_limit,DROP COLUMN entered_by,DROP COLUMN reviewed_by""")
    op.execute("GRANT SELECT ON portal.term_result_lines TO portal_app")
