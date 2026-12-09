"""Report faculty workload from active course allocations."""

from alembic import op

revision = "0068_faculty_workload"
down_revision = "0067_staff_action_policy"
branch_labels = None
depends_on = None

SIGNATURE = "management_faculty_workload()"


def upgrade():
    op.execute("""CREATE FUNCTION portal.management_faculty_workload()
      RETURNS TABLE(group_key text,label text,metrics jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH faculty AS (
        SELECT p.institution_id,p.user_id,p.full_name,b.id AS binding_id
        FROM portal.staff_actor() me
        JOIN portal.staff_profiles p USING(institution_id)
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
        JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id)=(p.institution_id,p.user_id)
        JOIN portal.users u ON u.id=p.user_id
        WHERE me.role='management' AND p.active AND m.active AND u.active AND b.active
          AND b.role IN ('professor','assistant_professor')
      ), allocations AS (
        SELECT DISTINCT f.institution_id,f.user_id,s.offering_id
        FROM faculty f JOIN portal.staff_offering_scope s
          ON (s.institution_id,s.user_id,s.binding_id)=(f.institution_id,f.user_id,f.binding_id)
      ), roster AS (
        SELECT DISTINCT institution_id,user_id,full_name FROM faculty
      )
      SELECT r.user_id::text,r.full_name,jsonb_build_object(
        'courses',count(a.offering_id),
        'upcoming_classes',coalesce(sum(s.upcoming),0),
        'attendance_due',coalesce(sum(s.due),0))
      FROM roster r LEFT JOIN allocations a USING(institution_id,user_id)
      LEFT JOIN LATERAL (
        SELECT count(*) FILTER (WHERE c.starts_at>statement_timestamp()) AS upcoming,
               count(*) FILTER (WHERE c.starts_at<=statement_timestamp()
                 AND c.attendance_published_at IS NULL) AS due
        FROM portal.class_sessions c
        WHERE (c.institution_id,c.offering_id)=(a.institution_id,a.offering_id)
          AND c.published AND c.status<>'cancelled'
      ) s ON true
      GROUP BY r.user_id,r.full_name
    $$""")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{SIGNATURE} TO portal_app")


def downgrade():
    op.execute(f"DROP FUNCTION portal.{SIGNATURE}")
