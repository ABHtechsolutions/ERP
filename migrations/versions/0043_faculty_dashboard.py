"""Show allocated teaching work on the faculty dashboard."""

from alembic import op

revision = "0043_faculty_dashboard"
down_revision = "0042_mentor_automation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION portal.faculty_dashboard()
      RETURNS TABLE(offering_id uuid, code text, title text, term text, enrolled bigint, attendance_due bigint,
                    next_class jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT o.id,c.code,c.title,t.label,roster.total,attendance.total,next_class.item
      FROM portal.staff_actor() me
      JOIN portal.staff_offering_scope x ON (x.institution_id,x.user_id,x.binding_id)=
        (me.institution_id,me.user_id,me.binding_id)
      JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id)
      JOIN portal.courses c ON (c.institution_id,c.id)=(o.institution_id,o.course_id)
      JOIN portal.semesters t ON (t.institution_id,t.id)=(o.institution_id,o.semester_id)
      CROSS JOIN LATERAL (
        SELECT count(*) AS total FROM portal.enrollments e
        WHERE (e.institution_id,e.offering_id)=(o.institution_id,o.id)
      ) roster
      CROSS JOIN LATERAL (
        SELECT count(*) AS total FROM portal.class_sessions s
        WHERE (s.institution_id,s.offering_id)=(o.institution_id,o.id)
          AND s.published AND s.status<>'cancelled'
          AND s.starts_at<=statement_timestamp() AND s.attendance_published_at IS NULL
      ) attendance
      LEFT JOIN LATERAL (
        SELECT jsonb_build_object('title',s.title,'starts_at',s.starts_at,'classroom',s.classroom) AS item
        FROM portal.class_sessions s WHERE (s.institution_id,s.offering_id)=(o.institution_id,o.id)
          AND s.published AND s.status<>'cancelled' AND s.starts_at>statement_timestamp()
        ORDER BY s.starts_at,s.id LIMIT 1
      ) next_class ON true
      WHERE me.role IN ('professor','assistant_professor') AND o.published
      ORDER BY c.code,t.label,o.id
    $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.faculty_dashboard() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.faculty_dashboard() TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.faculty_dashboard()")
