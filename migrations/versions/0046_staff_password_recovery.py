"""Reuse one-use password recovery for verified Staff addresses."""

from alembic import op

revision = "0046_staff_password_recovery"
down_revision = "0045_privileged_staff_roles"
branch_labels = None
depends_on = None

BEGIN = "begin_staff_password_recovery(text,text,uuid,bytea,boolean)"
COMPLETE = "(uuid,bytea,text)"


def upgrade():
    op.execute("ALTER TABLE portal.password_recovery ADD COLUMN staff boolean NOT NULL DEFAULT false")
    op.execute("""CREATE FUNCTION portal.begin_staff_password_recovery(campus text, login text, challenge uuid,
        digest bytea, demo boolean) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE account record;
    BEGIN
      SELECT p.institution_id,p.user_id,v.email INTO account
      FROM portal.staff_logins l JOIN portal.staff_profiles p USING(institution_id,user_id)
      JOIN portal.staff_invitations v USING(institution_id,user_id)
      JOIN portal.memberships m USING(institution_id,user_id)
      JOIN portal.institutions i ON i.id=l.institution_id JOIN portal.users u ON u.id=l.user_id
      WHERE i.slug=campus AND l.identifier=login AND i.demo_only=demo AND i.active
        AND p.active AND m.active AND u.active AND v.verified_at IS NOT NULL
        AND EXISTS (SELECT 1 FROM portal.staff_role_bindings b
          WHERE (b.institution_id,b.user_id)=(l.institution_id,l.user_id) AND b.active);
      IF NOT FOUND THEN RETURN NULL; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:'||account.user_id,0));
      IF (SELECT count(*) FROM portal.password_recovery r WHERE r.user_id=account.user_id
        AND r.requested_at>=clock_timestamp()-interval '15 minutes')>=3 THEN RETURN NULL; END IF;
      UPDATE portal.password_recovery SET used_at=clock_timestamp() WHERE user_id=account.user_id AND used_at IS NULL;
      INSERT INTO portal.password_recovery(id,institution_id,user_id,code_digest,expires_at,staff)
      VALUES(challenge,account.institution_id,account.user_id,digest,clock_timestamp()+interval '10 minutes',true);
      RETURN account.email;
    END $$""")
    op.execute(f"ALTER FUNCTION portal.complete_password_recovery{COMPLETE} RENAME TO consume_password_recovery")
    op.execute(f"REVOKE EXECUTE ON FUNCTION portal.consume_password_recovery{COMPLETE} FROM portal_app")
    op.execute("""CREATE FUNCTION portal.complete_password_recovery(challenge uuid,digest bytea,new_hash text)
      RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT CASE WHEN EXISTS(SELECT 1 FROM portal.password_recovery r WHERE r.id=challenge AND NOT r.staff)
        THEN portal.consume_password_recovery(challenge,digest,new_hash) ELSE false END
    $$""")
    op.execute("""CREATE FUNCTION portal.complete_staff_password_recovery(challenge uuid,digest bytea,new_hash text)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      PERFORM 1 FROM portal.password_recovery r JOIN portal.staff_profiles p USING(institution_id,user_id)
        WHERE r.id=challenge AND r.staff AND p.active
          AND EXISTS (SELECT 1 FROM portal.staff_role_bindings b
            WHERE (b.institution_id,b.user_id)=(r.institution_id,r.user_id) AND b.active)
        FOR SHARE OF p;
      IF NOT FOUND THEN RETURN false; END IF;
      RETURN portal.consume_password_recovery(challenge,digest,new_hash);
    END $$""")
    for function in (BEGIN, "complete_password_recovery"+COMPLETE, "complete_staff_password_recovery"+COMPLETE):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.password_recovery WHERE staff)
      THEN RAISE EXCEPTION 'Preserve Staff recovery records before downgrading'; END IF; END $$""")
    for function in (BEGIN, "complete_password_recovery"+COMPLETE, "complete_staff_password_recovery"+COMPLETE):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute(f"ALTER FUNCTION portal.consume_password_recovery{COMPLETE} RENAME TO complete_password_recovery")
    op.execute(f"GRANT EXECUTE ON FUNCTION portal.complete_password_recovery{COMPLETE} TO portal_app")
    op.execute("ALTER TABLE portal.password_recovery DROP COLUMN staff")
