"""Find authorized Staff responders for escalated support tickets."""

from alembic import op

revision = "0056_support_staff_routing"
down_revision = "0055_invoice_detail_export"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER FUNCTION portal.support_assignees(uuid) RENAME TO legacy_support_assignees")
    op.execute("REVOKE EXECUTE ON FUNCTION portal.legacy_support_assignees(uuid) FROM portal_app")
    op.execute("""CREATE FUNCTION portal.support_assignees(target uuid)
      RETURNS TABLE(user_id uuid,identifier text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      IF nullif(current_setting('portal.staff_session',true),'') IS NULL THEN
        RETURN QUERY SELECT * FROM portal.legacy_support_assignees(target);
        RETURN;
      END IF;
      RETURN QUERY SELECT p.user_id,p.full_name
        FROM portal.staff_actor() me JOIN portal.support_tickets t USING(institution_id)
        JOIN portal.support_category_routes r ON (r.institution_id,r.category)=(t.institution_id,t.category)
        JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(r.institution_id,r.assignee_id)
        JOIN portal.staff_role_bindings b ON (b.institution_id,b.user_id)=(p.institution_id,p.user_id)
        JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
        JOIN portal.users u ON u.id=p.user_id
        WHERE me.role='support' AND t.assignee_id=me.user_id AND t.id=target AND t.status='in_progress'
          AND t.category<>'doubt' AND p.user_id NOT IN (t.user_id,me.user_id)
          AND b.role='support' AND b.active AND p.active AND m.active AND u.active
        ORDER BY p.full_name,p.user_id;
    END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.support_assignees(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION portal.support_assignees(uuid) TO portal_app")


def downgrade():
    op.execute("DROP FUNCTION portal.support_assignees(uuid)")
    op.execute("ALTER FUNCTION portal.legacy_support_assignees(uuid) RENAME TO support_assignees")
    op.execute("GRANT EXECUTE ON FUNCTION portal.support_assignees(uuid) TO portal_app")
