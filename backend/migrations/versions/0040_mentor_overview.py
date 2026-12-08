"""Expose scoped academic profiles and institution-configured mentor risk signals."""

from alembic import op

revision = "0040_mentor_overview"
down_revision = "0039_management_queues"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE portal.mentor_risk_settings (
      institution_id uuid PRIMARY KEY REFERENCES portal.institutions,
      overdue_assignment_threshold integer CHECK(overdue_assignment_threshold BETWEEN 1 AND 1000)
    )""")
    op.execute("ALTER TABLE portal.mentor_risk_settings ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.mentor_risk_policy() RETURNS TABLE(overdue_threshold integer)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.overdue_assignment_threshold FROM portal.staff_actor() me
      LEFT JOIN portal.mentor_risk_settings p USING(institution_id) WHERE me.role='management'
      $$""")
    op.execute("""CREATE FUNCTION portal.set_mentor_risk_policy(threshold integer) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN false; END IF;
      INSERT INTO portal.mentor_risk_settings VALUES(me.institution_id,threshold)
      ON CONFLICT(institution_id) DO UPDATE SET overdue_assignment_threshold=EXCLUDED.overdue_assignment_threshold
        WHERE mentor_risk_settings.overdue_assignment_threshold IS DISTINCT FROM EXCLUDED.overdue_assignment_threshold;
      IF FOUND THEN
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'mentoring','risk_policy',me.institution_id,threshold::text);
      END IF;
      RETURN true;
    END $$""")
    op.execute("""CREATE FUNCTION portal.mentee_academic_profile(target uuid) RETURNS jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT jsonb_build_object('id',s.id,'name',s.full_name,'roll_number',s.roll_number,'program',p.name,
        'semester',s.semester,
        'attendance_percent',attendance.percent,'attendance_threshold',cfg.minimum_attendance,
        'overdue_assignments',tasks.total,'overdue_threshold',risk.overdue_assignment_threshold,
        'attendance_risk',coalesce(attendance.percent<cfg.minimum_attendance,false),
        'assignment_risk',coalesce(tasks.total>=risk.overdue_assignment_threshold,false),
        'courses',coalesce(learning.items,'[]'::jsonb),'latest_result',results.item)
      FROM portal.staff_actor() me JOIN portal.staff_mentee_scope x
        ON (x.institution_id,x.user_id,x.binding_id)=(me.institution_id,me.user_id,me.binding_id)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
      JOIN portal.programs p ON (p.institution_id,p.id)=(s.institution_id,s.program_id)
      LEFT JOIN portal.academic_settings cfg ON cfg.institution_id=s.institution_id
      LEFT JOIN portal.mentor_risk_settings risk ON risk.institution_id=s.institution_id
      CROSS JOIN LATERAL (
        SELECT round(100*avg(m.credit),2) AS percent FROM portal.attendance_marks m
        JOIN portal.class_sessions c ON (c.institution_id,c.id)=(m.institution_id,m.session_id)
        WHERE (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
          AND c.attendance_published_at<=statement_timestamp()
      ) attendance
      CROSS JOIN LATERAL (
        SELECT count(*) AS total FROM portal.enrollments e
        JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
        JOIN portal.assignments a ON (a.institution_id,a.offering_id)=(o.institution_id,o.id)
        WHERE (e.institution_id,e.user_id)=(s.institution_id,s.user_id) AND o.published AND a.published
          AND a.due_at<statement_timestamp()
          AND NOT EXISTS (SELECT 1 FROM portal.assignment_submissions sub
            WHERE (sub.institution_id,sub.assignment_id,sub.user_id)=(a.institution_id,a.id,s.user_id))
      ) tasks
      CROSS JOIN LATERAL (
        SELECT jsonb_agg(jsonb_build_object('title',c.title,'code',c.code,'term',t.label)
                         ORDER BY t.label,c.code) AS items
        FROM portal.enrollments e JOIN portal.course_offerings o ON (o.institution_id,o.id)=(e.institution_id,e.offering_id)
        JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
        JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
        WHERE (e.institution_id,e.user_id)=(s.institution_id,s.user_id) AND o.published
      ) learning
      LEFT JOIN LATERAL (
        SELECT jsonb_build_object('term',t.label,'version',r.version,'sgpa',r.sgpa,'cgpa',r.cgpa,
          'promotion_status',r.promotion_status) AS item
        FROM portal.term_results r JOIN portal.semesters t ON (t.institution_id,t.id)=(r.institution_id,r.semester_id)
        WHERE (r.institution_id,r.user_id)=(s.institution_id,s.user_id) AND r.published_at<=statement_timestamp()
        ORDER BY r.published_at DESC,r.version DESC,r.id LIMIT 1
      ) results ON true
      WHERE me.role='mentor' AND s.id=target
      $$""")
    for function in ("mentor_risk_policy()", "set_mentor_risk_policy(integer)", "mentee_academic_profile(uuid)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.mentor_risk_settings)
      THEN RAISE EXCEPTION 'Preserve configured mentor risk policy before downgrading'; END IF; END $$""")
    op.execute("DROP FUNCTION portal.mentee_academic_profile(uuid)")
    op.execute("DROP FUNCTION portal.set_mentor_risk_policy(integer)")
    op.execute("DROP FUNCTION portal.mentor_risk_policy()")
    op.execute("DROP TABLE portal.mentor_risk_settings")
