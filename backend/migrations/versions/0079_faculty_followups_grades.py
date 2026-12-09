"""Link course reports to Student chat and validate configured grading bands."""

from alembic import op

revision = "0079_faculty_followups_grades"
down_revision = "0078_mentor_academic_notices"
branch_labels = None
depends_on = None

FUNCTIONS = ("faculty_report_contacts(uuid,uuid[])", "staff_grade_policy()",
             "set_staff_grade_policy(jsonb)")


def upgrade():
    op.execute("""CREATE FUNCTION portal.faculty_report_contacts(target uuid, students uuid[])
      RETURNS TABLE(student_id uuid,contact_id uuid)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT DISTINCT s.id,chat.contact
      FROM portal.staff_actor() me
      JOIN portal.staff_offering_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.enrollments e ON (e.institution_id,e.offering_id)=(x.institution_id,x.offering_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(e.institution_id,e.user_id)
      JOIN portal.campus_chat_scope() chat ON (chat.campus,chat.learner,chat.staff)=(s.institution_id,s.user_id,me.user_id)
      WHERE me.role IN ('professor','assistant_professor') AND x.offering_id=target
        AND s.id=ANY(students) AND NOT chat.direction
    $$""")
    op.execute("""CREATE TABLE portal.staff_grade_policies (
      institution_id uuid PRIMARY KEY REFERENCES portal.institutions,
      bands jsonb NOT NULL
    );
    ALTER TABLE portal.staff_grade_policies ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.staff_grade_policy() RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce(p.bands,'[]'::jsonb)
      FROM portal.staff_actor() me LEFT JOIN portal.staff_grade_policies p USING(institution_id)
      WHERE me.role IN ('management','exam_cell')
    $$""")
    op.execute("""CREATE FUNCTION portal.set_staff_grade_policy(bands jsonb) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; previous jsonb;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        SELECT p.bands INTO previous FROM portal.staff_grade_policies p WHERE p.institution_id=me.institution_id;
        IF coalesce(previous,'[]'::jsonb)=bands THEN RETURN 'ok'; END IF;
        IF bands='[]'::jsonb THEN
          DELETE FROM portal.staff_grade_policies WHERE institution_id=me.institution_id;
        ELSE
          INSERT INTO portal.staff_grade_policies VALUES(me.institution_id,bands)
          ON CONFLICT(institution_id) DO UPDATE SET bands=excluded.bands;
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'marks','grade_policy',me.institution_id,
          previous::text,bands::text);
        RETURN 'ok';
      END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")
    op.execute("""CREATE FUNCTION portal.enforce_staff_grade_band() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE expected text;
      BEGIN
        IF NEW.mark_state<>'ready' OR
          (OLD.mark_state,OLD.internal_marks,OLD.external_marks,OLD.grade) IS NOT DISTINCT FROM
          (NEW.mark_state,NEW.internal_marks,NEW.external_marks,NEW.grade) THEN RETURN NEW; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=NEW.institution_id FOR SHARE;
        SELECT band->>'grade' INTO expected
        FROM portal.staff_grade_policies p CROSS JOIN LATERAL jsonb_array_elements(p.bands) band
        WHERE p.institution_id=NEW.institution_id
          AND 100*(NEW.internal_marks+NEW.external_marks)>=
              (band->>'minimum')::int*(NEW.internal_limit+NEW.external_limit)
        ORDER BY (band->>'minimum')::int DESC LIMIT 1;
        IF FOUND AND NEW.grade IS DISTINCT FROM expected THEN
          RAISE EXCEPTION 'Grade does not match the institution grading policy' USING ERRCODE='23514', CONSTRAINT='staff_grade_band';
        END IF;
        RETURN NEW;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.enforce_staff_grade_band() FROM PUBLIC")
    op.execute("""CREATE TRIGGER enforce_staff_grade_band BEFORE UPDATE ON portal.term_result_lines
      FOR EACH ROW EXECUTE FUNCTION portal.enforce_staff_grade_band()""")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.staff_grade_policies) THEN RAISE EXCEPTION 'Preserve grading policies'; END IF;
    END $$""")
    op.execute("DROP TRIGGER enforce_staff_grade_band ON portal.term_result_lines")
    op.execute("DROP FUNCTION portal.enforce_staff_grade_band()")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.staff_grade_policies")
