"""Add first-login password changes, contact preferences and one-use recovery."""

from alembic import op

revision = "0021_account_setup"
down_revision = "0020_assessment_authoring"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE portal.users ADD COLUMN must_change_password boolean NOT NULL DEFAULT false")
    op.execute("""ALTER TABLE portal.students
        ADD COLUMN email_notifications boolean NOT NULL DEFAULT false,
        ADD COLUMN sms_notifications boolean NOT NULL DEFAULT false""")
    op.execute("GRANT UPDATE (email_notifications,sms_notifications) ON portal.students TO portal_app")
    op.execute("""CREATE TABLE portal.password_recovery (
        id uuid PRIMARY KEY, institution_id uuid NOT NULL, user_id uuid NOT NULL,
        code_digest bytea NOT NULL CHECK (octet_length(code_digest) = 32),
        requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        expires_at timestamptz NOT NULL,
        used_at timestamptz, failed_attempts integer NOT NULL DEFAULT 0,
        FOREIGN KEY (institution_id,user_id) REFERENCES portal.memberships (institution_id,user_id)
    )""")
    op.execute("ALTER TABLE portal.password_recovery ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE INDEX password_recovery_account_recent
        ON portal.password_recovery (institution_id,user_id,requested_at)""")
    op.execute("""CREATE FUNCTION portal.begin_password_recovery(campus text, login text, challenge uuid, digest bytea,
        demo boolean) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE account record;
    BEGIN
        SELECT s.institution_id,s.user_id,s.email INTO account FROM portal.students s
        JOIN portal.institutions i ON i.id = s.institution_id
        JOIN portal.student_logins l USING (institution_id,user_id)
        JOIN portal.users u ON u.id = s.user_id
        JOIN portal.memberships m ON (m.institution_id,m.user_id) = (s.institution_id,s.user_id)
        WHERE i.slug = campus AND l.identifier = login AND i.active AND u.active AND m.active AND i.demo_only = demo;
        IF NOT FOUND OR account.email IS NULL THEN RETURN NULL; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:' || account.user_id, 0));
        IF (SELECT count(*) FROM portal.password_recovery WHERE user_id = account.user_id
          AND requested_at >= clock_timestamp() - interval '15 minutes') >= 3 THEN RETURN NULL; END IF;
        UPDATE portal.password_recovery SET used_at = clock_timestamp()
        WHERE user_id = account.user_id AND used_at IS NULL;
        INSERT INTO portal.password_recovery (id,institution_id,user_id,code_digest,expires_at)
        VALUES (challenge,account.institution_id,account.user_id,digest,clock_timestamp() + interval '10 minutes');
        RETURN account.email;
    END $$""")
    op.execute("""CREATE FUNCTION portal.complete_password_recovery(challenge uuid,digest bytea,new_hash text)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE item portal.password_recovery%ROWTYPE;
    BEGIN
        SELECT * INTO item FROM portal.password_recovery WHERE id = challenge;
        IF NOT FOUND THEN RETURN false; END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:' || item.user_id, 0));
        SELECT * INTO item FROM portal.password_recovery WHERE id = challenge FOR UPDATE;
        IF item.used_at IS NOT NULL OR item.expires_at <= clock_timestamp() OR item.failed_attempts >= 5
          OR NOT EXISTS (SELECT 1 FROM portal.memberships m JOIN portal.users u ON u.id = m.user_id
                         JOIN portal.institutions i ON i.id = m.institution_id
                         WHERE (m.institution_id,m.user_id) = (item.institution_id,item.user_id)
                         AND i.active AND m.active AND u.active) THEN RETURN false; END IF;
        IF item.code_digest <> digest THEN
            UPDATE portal.password_recovery SET failed_attempts = failed_attempts + 1 WHERE id = challenge;
            RETURN false;
        END IF;
        UPDATE portal.password_recovery SET used_at = clock_timestamp() WHERE user_id = item.user_id AND used_at IS NULL;
        UPDATE portal.users SET password_hash = new_hash, must_change_password = false WHERE id = item.user_id;
        UPDATE portal.sessions SET revoked_at = clock_timestamp() WHERE user_id = item.user_id AND revoked_at IS NULL;
        RETURN true;
    END $$""")
    op.execute("""CREATE FUNCTION portal.change_own_password(prior_hash text, new_hash text)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
    DECLARE actor uuid := nullif(current_setting('portal.user_id',true),'')::uuid;
    BEGIN
        PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:' || actor, 0));
        UPDATE portal.users SET password_hash = new_hash, must_change_password = false
            WHERE id = actor AND password_hash = prior_hash AND active;
        IF NOT FOUND THEN RETURN false; END IF;
        UPDATE portal.password_recovery SET used_at = clock_timestamp() WHERE user_id = actor AND used_at IS NULL;
        UPDATE portal.sessions SET revoked_at = clock_timestamp() WHERE user_id = actor AND revoked_at IS NULL;
        RETURN true;
    END $$""")
    for name in ("begin_password_recovery(text, text, uuid, bytea, boolean)",
                 "complete_password_recovery(uuid, bytea, text)", "change_own_password(text, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{name} TO portal_app")


def downgrade():
    raise RuntimeError("Account recovery and credential changes must be preserved.")
