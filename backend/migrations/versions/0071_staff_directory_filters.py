"""Search Staff accounts and filter by active role, status and department scope."""

from alembic import op

revision = "0071_staff_directory_filters"
down_revision = "0070_batch_notices"
branch_labels = None
depends_on = None

SIGNATURE = "search_staff_directory(text,text,text,uuid,integer,integer)"


def upgrade():
    op.execute("""CREATE FUNCTION portal.search_staff_directory(
        query text, role_filter text, status_filter text, department uuid, page_size integer, page_start integer
      ) RETURNS TABLE(user_id uuid,full_name text,roles text[],active boolean,email text,staff_identifier text,
                      invitation_id uuid,accepted_at timestamptz,verified_at timestamptz,departments jsonb)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH directory AS (
        SELECT p.user_id,p.full_name,scopes.roles,scopes.departments,
          p.active AND m.active AND u.active AS active,
          i.email,i.staff_identifier,i.id AS invitation_id,i.accepted_at,i.verified_at
        FROM portal.staff_actor() me JOIN portal.staff_profiles p USING(institution_id)
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
        JOIN portal.users u ON u.id=p.user_id
        LEFT JOIN portal.staff_invitations i ON (i.institution_id,i.user_id)=(p.institution_id,p.user_id)
        CROSS JOIN LATERAL (
          SELECT ARRAY(
            SELECT b.role FROM portal.staff_role_bindings b
            WHERE (b.institution_id,b.user_id)=(p.institution_id,p.user_id) AND b.active ORDER BY b.role
          ) AS roles, coalesce((
            SELECT jsonb_agg(jsonb_build_object('id',d.id,'name',d.name) ORDER BY d.name,d.id)
            FROM portal.departments d WHERE d.institution_id=p.institution_id AND EXISTS (
              SELECT 1 FROM portal.staff_department_scope x
              JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
              WHERE (x.institution_id,x.user_id,x.department_id)=(p.institution_id,p.user_id,d.id) AND b.active
            )
          ),'[]'::jsonb) AS departments
        ) scopes
        WHERE me.role='user_admin' AND (
          query IS NULL OR strpos(lower(p.full_name),lower(query))>0
          OR strpos(lower(i.email),lower(query))>0 OR strpos(lower(i.staff_identifier),lower(query))>0
        )
      )
      SELECT d.user_id,d.full_name,d.roles,d.active,d.email,d.staff_identifier,
        d.invitation_id,d.accepted_at,d.verified_at,d.departments
      FROM directory d
      WHERE (role_filter IS NULL OR role_filter=ANY(d.roles))
        AND (department IS NULL OR d.departments @> jsonb_build_array(jsonb_build_object('id',department)))
        AND (status_filter IS NULL OR status_filter=CASE
          WHEN d.active THEN 'active' WHEN d.verified_at IS NOT NULL THEN 'inactive'
          WHEN d.accepted_at IS NOT NULL THEN 'awaiting_activation'
          WHEN d.invitation_id IS NOT NULL THEN 'invited' ELSE 'inactive' END)
      ORDER BY lower(d.full_name),d.user_id LIMIT greatest(1,least(page_size,201)) OFFSET greatest(0,page_start)
    $$""")
    op.execute(f"REVOKE ALL ON FUNCTION portal.{SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.{SIGNATURE} TO portal_app")


def downgrade():
    op.execute(f"DROP FUNCTION portal.{SIGNATURE}")
