"""Store encrypted Staff authenticator seeds and one-use recovery codes."""

from alembic import op

revision = "0047_staff_mfa"
down_revision = "0046_staff_password_recovery"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "staff_mfa_enrolled(uuid,uuid)", "staff_mfa_seed(uuid,uuid,text)",
    "consume_staff_mfa(uuid,uuid,bigint,bytea)", "staff_mfa_password()",
    "enroll_staff_mfa(text,text,bigint,bytea[],text,bigint,bytea)",
)


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public")
    op.execute("""CREATE TABLE portal.staff_mfa (
      institution_id uuid NOT NULL,user_id uuid NOT NULL,seed bytea NOT NULL,last_counter bigint NOT NULL,
      PRIMARY KEY(institution_id,user_id), FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_profiles
    )""")
    op.execute("""CREATE TABLE portal.staff_mfa_recovery_codes (
      institution_id uuid NOT NULL,user_id uuid NOT NULL,digest bytea NOT NULL CHECK(octet_length(digest)=32),
      PRIMARY KEY(institution_id,user_id,digest),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_mfa ON DELETE CASCADE
    )""")
    op.execute("ALTER TABLE portal.staff_mfa ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE portal.staff_mfa_recovery_codes ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.staff_mfa_enrolled(campus uuid,target uuid) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT EXISTS(SELECT 1 FROM portal.staff_mfa WHERE (institution_id,user_id)=(campus,target))
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_mfa_seed(campus uuid,target uuid,encryption_key text) RETURNS text
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT public.pgp_sym_decrypt(seed,encryption_key) FROM portal.staff_mfa
      WHERE (institution_id,user_id)=(campus,target)
    $$""")
    op.execute("""CREATE FUNCTION portal.consume_staff_mfa(campus uuid,target uuid,counter bigint,backup bytea)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    BEGIN
      IF counter IS NOT NULL AND backup IS NULL THEN
        UPDATE portal.staff_mfa SET last_counter=counter WHERE (institution_id,user_id)=(campus,target)
          AND last_counter<counter;
      ELSIF counter IS NULL AND backup IS NOT NULL THEN
        DELETE FROM portal.staff_mfa_recovery_codes
        WHERE (institution_id,user_id,digest)=(campus,target,backup);
      ELSE RETURN false;
      END IF;
      RETURN FOUND;
    END $$""")
    op.execute("""CREATE FUNCTION portal.staff_mfa_password() RETURNS text
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT u.password_hash FROM portal.staff_actor() a JOIN portal.users u ON u.id=a.user_id
    $$""")
    op.execute("""CREATE FUNCTION portal.enroll_staff_mfa(
      setup_seed text,encryption_key text,counter bigint,codes bytea[],prior_hash text,
      prior_counter bigint,prior_backup bytea
    ) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE a record;
    BEGIN
      SELECT * INTO a FROM portal.staff_actor();
      IF NOT FOUND THEN RETURN false; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('password-recovery:'||a.user_id,0));
      IF NOT EXISTS(SELECT 1 FROM portal.users WHERE id=a.user_id AND password_hash=prior_hash) THEN RETURN false; END IF;
      IF portal.staff_mfa_enrolled(a.institution_id,a.user_id)
        AND NOT portal.consume_staff_mfa(a.institution_id,a.user_id,prior_counter,prior_backup) THEN RETURN false;
      END IF;
      INSERT INTO portal.staff_mfa VALUES(a.institution_id,a.user_id,
        public.pgp_sym_encrypt(setup_seed,encryption_key,'cipher-algo=aes256'),counter)
      ON CONFLICT(institution_id,user_id) DO UPDATE SET seed=EXCLUDED.seed,last_counter=EXCLUDED.last_counter;
      DELETE FROM portal.staff_mfa_recovery_codes WHERE (institution_id,user_id)=(a.institution_id,a.user_id);
      INSERT INTO portal.staff_mfa_recovery_codes SELECT a.institution_id,a.user_id,unnest(codes);
      UPDATE portal.sessions SET revoked_at=clock_timestamp()
        WHERE (institution_id,user_id)=(a.institution_id,a.user_id) AND staff AND revoked_at IS NULL;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(a.institution_id,a.user_id,a.binding_id,a.role,'staff_access','enroll_mfa',a.user_id,'enabled');
      RETURN true;
    END $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.staff_mfa)
      THEN RAISE EXCEPTION 'Preserve Staff MFA enrollments before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.staff_mfa_recovery_codes, portal.staff_mfa")
