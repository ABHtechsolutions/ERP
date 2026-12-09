"""Store explicitly provisioned Staff OIDC links and one-use exchanges."""

from alembic import op

revision = "0076_staff_oidc"
down_revision = "0075_faculty_templates"
branch_labels = None
depends_on = None

LOOKUP = "staff_oidc_account(text,text,text)"
CLAIM = "consume_staff_oidc_exchange(uuid,timestamptz)"


def upgrade():
    op.execute("""CREATE TABLE portal.staff_oidc_links (
      institution_id uuid NOT NULL, issuer text NOT NULL, subject text NOT NULL, user_id uuid NOT NULL,
      PRIMARY KEY(institution_id,issuer,subject), UNIQUE(institution_id,issuer,user_id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_profiles
    );
    CREATE TABLE portal.staff_oidc_exchanges (id uuid PRIMARY KEY, expires_at timestamptz NOT NULL);
    ALTER TABLE portal.staff_oidc_links ENABLE ROW LEVEL SECURITY;
    ALTER TABLE portal.staff_oidc_exchanges ENABLE ROW LEVEL SECURITY;
    """)
    op.execute("""CREATE FUNCTION portal.staff_oidc_account(campus text,provider text,external_subject text)
      RETURNS TABLE(institution_id uuid,user_id uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT l.institution_id,l.user_id
      FROM portal.staff_oidc_links l JOIN portal.institutions i ON i.id=l.institution_id
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(l.institution_id,l.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(l.institution_id,l.user_id)
      JOIN portal.users u ON u.id=l.user_id
      WHERE i.slug=campus AND l.issuer=provider AND l.subject=external_subject
        AND i.active AND NOT i.demo_only AND p.active AND m.active AND u.active
        AND EXISTS(SELECT 1 FROM portal.staff_role_bindings b
          WHERE (b.institution_id,b.user_id)=(l.institution_id,l.user_id) AND b.active)
    $$""")
    op.execute("""CREATE FUNCTION portal.consume_staff_oidc_exchange(ticket uuid,expires timestamptz)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        IF expires<=clock_timestamp() OR expires>clock_timestamp()+interval '10 minutes' THEN RETURN false; END IF;
        DELETE FROM portal.staff_oidc_exchanges WHERE expires_at<=clock_timestamp();
        INSERT INTO portal.staff_oidc_exchanges VALUES(ticket,expires) ON CONFLICT DO NOTHING;
        RETURN FOUND;
      END $$""")
    op.execute("""CREATE FUNCTION portal.revoke_staff_oidc_link_sessions()
      RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:'||OLD.user_id,0));
        UPDATE portal.sessions SET revoked_at=clock_timestamp()
        WHERE (institution_id,user_id)=(OLD.institution_id,OLD.user_id) AND staff AND revoked_at IS NULL;
        RETURN OLD;
      END $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.revoke_staff_oidc_link_sessions() FROM PUBLIC")
    op.execute("""CREATE TRIGGER revoke_staff_oidc_link_sessions
        AFTER DELETE OR UPDATE ON portal.staff_oidc_links
        FOR EACH ROW EXECUTE FUNCTION portal.revoke_staff_oidc_link_sessions()""")
    for signature in (LOOKUP, CLAIM):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.staff_oidc_links) THEN RAISE EXCEPTION 'Preserve provisioned Staff OIDC links'; END IF;
    END $$""")
    op.execute(f"DROP FUNCTION portal.{CLAIM}")
    op.execute(f"DROP FUNCTION portal.{LOOKUP}")
    op.execute("DROP TABLE portal.staff_oidc_exchanges,portal.staff_oidc_links")
    op.execute("DROP FUNCTION portal.revoke_staff_oidc_link_sessions()")
