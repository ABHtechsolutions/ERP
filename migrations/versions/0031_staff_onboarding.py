"""Add one-use Staff invitations, activation, role revocation and deactivation."""

from alembic import op

revision = "0031_staff_onboarding"
down_revision = "0030_admissions_enrollment"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "staff_directory()", "invite_staff(uuid,text,text,text,text,bytea)",
    "claim_staff_invitation(uuid,bytea,text)", "staff_account_status(uuid,boolean)",
    "staff_set_operational_role(uuid,text,boolean)",
)

# Management and user administration grants require a separate privileged workflow.
OPERATIONAL_ROLES = """('professor','assistant_professor','mentor','hod','admissions','finance',
                       'exam_cell','academic_coordinator','hr','support','hostel_transport')"""


def upgrade():
    op.execute("""CREATE TABLE portal.staff_invitations (
      institution_id uuid NOT NULL, id uuid NOT NULL, user_id uuid NOT NULL,
      email text NOT NULL, staff_identifier text NOT NULL,
      digest bytea CHECK(octet_length(digest)=32), expires_at timestamptz,
      accepted_at timestamptz, verified_at timestamptz, verified_by uuid,
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,verified_by) REFERENCES portal.memberships
    )""")
    op.execute("ALTER TABLE portal.staff_invitations ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.staff_directory()
      RETURNS TABLE(user_id uuid,full_name text,roles text[],active boolean,email text,staff_identifier text,
                    invitation_id uuid,accepted_at timestamptz,verified_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.user_id,p.full_name,ARRAY(SELECT b.role FROM portal.staff_role_bindings b
        WHERE (b.institution_id,b.user_id)=(p.institution_id,p.user_id) AND b.active ORDER BY b.role),
        p.active AND m.active AND u.active, i.email,i.staff_identifier,i.id,i.accepted_at,i.verified_at
      FROM portal.staff_actor() me JOIN portal.staff_profiles p USING(institution_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      LEFT JOIN portal.staff_invitations i ON (i.institution_id,i.user_id)=(p.institution_id,p.user_id)
      WHERE me.role='user_admin' ORDER BY p.full_name,p.user_id LIMIT 200
      $$""")
    op.execute(f"""CREATE FUNCTION portal.invite_staff(target uuid, staff_name text, staff_email text, employee_code text,
                                                       initial_role text, invitation_digest bytea)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; item portal.staff_invitations%ROWTYPE; account uuid;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='user_admin';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF initial_role NOT IN {OPERATIONAL_ROLES} OR employee_code=staff_email THEN RETURN 'invalid'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended(me.institution_id::text||target::text||'staff-invite',0));
      SELECT * INTO item FROM portal.staff_invitations WHERE (institution_id,id)=(me.institution_id,target) FOR UPDATE;
      IF FOUND THEN
        IF item.accepted_at IS NOT NULL OR item.email<>staff_email OR item.staff_identifier<>employee_code
          OR NOT EXISTS (SELECT 1 FROM portal.staff_profiles p JOIN portal.staff_role_bindings b USING(institution_id,user_id)
             WHERE (p.institution_id,p.user_id,p.full_name,b.role)=(me.institution_id,item.user_id,staff_name,initial_role)
               AND b.active) THEN RETURN 'conflict'; END IF;
        account := item.user_id;
        UPDATE portal.staff_invitations SET digest=invitation_digest,expires_at=clock_timestamp()+interval '48 hours'
          WHERE (institution_id,id)=(me.institution_id,target);
      ELSE
        IF EXISTS (SELECT 1 FROM portal.student_logins l WHERE l.institution_id=me.institution_id
          AND l.identifier IN (staff_email,employee_code)) THEN RETURN 'conflict'; END IF;
        BEGIN
          INSERT INTO portal.users(password_hash) VALUES ('') RETURNING id INTO account;
          INSERT INTO portal.memberships(institution_id,user_id,active) VALUES(me.institution_id,account,false);
          INSERT INTO portal.staff_profiles(institution_id,user_id,full_name,active)
            VALUES(me.institution_id,account,staff_name,false);
          INSERT INTO portal.staff_logins(institution_id,user_id,identifier)
            VALUES(me.institution_id,account,employee_code),(me.institution_id,account,staff_email);
          INSERT INTO portal.staff_role_bindings(institution_id,user_id,role) VALUES(me.institution_id,account,initial_role);
          INSERT INTO portal.staff_invitations(institution_id,id,user_id,email,staff_identifier,digest,expires_at)
            VALUES(me.institution_id,target,account,staff_email,employee_code,invitation_digest,clock_timestamp()+interval '48 hours');
        EXCEPTION WHEN unique_violation THEN RETURN 'conflict';
        END;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_accounts','invite',account,'awaiting_password');
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.claim_staff_invitation(target uuid, invitation_digest bytea, new_hash text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE item portal.staff_invitations%ROWTYPE;
    BEGIN
      SELECT i.* INTO item FROM portal.staff_invitations i JOIN portal.institutions c ON c.id=i.institution_id
      WHERE i.id=target AND i.digest=invitation_digest AND i.expires_at>clock_timestamp()
        AND i.accepted_at IS NULL AND c.active FOR UPDATE OF i;
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      IF new_hash IS NULL THEN RETURN 'ok'; END IF;
      UPDATE portal.users SET password_hash=new_hash WHERE id=item.user_id;
      UPDATE portal.staff_invitations SET accepted_at=clock_timestamp(),digest=NULL,expires_at=NULL
        WHERE (institution_id,id)=(item.institution_id,item.id);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.staff_account_status(target uuid, enable boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record; previous boolean;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='user_admin';
      IF NOT FOUND OR me.user_id=target THEN RETURN 'missing'; END IF;
      SELECT active INTO previous FROM portal.staff_profiles WHERE (institution_id,user_id)=(me.institution_id,target) FOR UPDATE;
      IF NOT FOUND OR EXISTS (
        SELECT 1 FROM portal.staff_role_bindings b WHERE (b.institution_id,b.user_id)=(me.institution_id,target)
          AND b.role IN ('management','user_admin')
      ) THEN RETURN 'missing'; END IF;
      IF enable AND NOT EXISTS (SELECT 1 FROM portal.staff_invitations i
          WHERE (i.institution_id,i.user_id)=(me.institution_id,target) AND i.accepted_at IS NOT NULL)
      THEN RETURN 'conflict'; END IF;
      IF previous=enable THEN RETURN 'ok'; END IF;
      UPDATE portal.staff_profiles SET active=enable WHERE (institution_id,user_id)=(me.institution_id,target);
      IF enable THEN
        UPDATE portal.memberships SET active=true WHERE (institution_id,user_id)=(me.institution_id,target);
        UPDATE portal.staff_invitations SET verified_at=coalesce(verified_at,clock_timestamp()),
          verified_by=coalesce(verified_by,me.user_id) WHERE (institution_id,user_id)=(me.institution_id,target);
      ELSE
        UPDATE portal.sessions SET revoked_at=clock_timestamp()
        WHERE (institution_id,user_id)=(me.institution_id,target) AND staff AND revoked_at IS NULL;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_accounts','activation',target,previous::text,enable::text);
      RETURN 'ok';
    END $$""")
    op.execute(f"""CREATE FUNCTION portal.staff_set_operational_role(target uuid, role_code text, enable boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE me record;
    BEGIN
      SELECT * INTO me FROM portal.staff_actor() WHERE role='user_admin';
      IF NOT FOUND OR me.user_id=target OR role_code NOT IN {OPERATIONAL_ROLES} THEN RETURN 'missing'; END IF;
      PERFORM 1 FROM portal.staff_profiles WHERE (institution_id,user_id)=(me.institution_id,target) FOR UPDATE;
      IF NOT FOUND OR EXISTS (
        SELECT 1 FROM portal.staff_role_bindings b WHERE (b.institution_id,b.user_id)=(me.institution_id,target)
          AND b.role IN ('management','user_admin')
      ) THEN RETURN 'missing'; END IF;
      IF enable THEN
        INSERT INTO portal.staff_role_bindings(institution_id,user_id,role,active) VALUES(me.institution_id,target,role_code,true)
        ON CONFLICT(institution_id,user_id,role) DO UPDATE SET active=true WHERE NOT staff_role_bindings.active;
        IF NOT FOUND THEN RETURN 'ok'; END IF;
      ELSE
        UPDATE portal.staff_role_bindings SET active=false
        WHERE (institution_id,user_id,role)=(me.institution_id,target,role_code) AND active;
        IF NOT FOUND THEN RETURN 'ok'; END IF;
        UPDATE portal.sessions SET revoked_at=clock_timestamp()
        WHERE (institution_id,user_id)=(me.institution_id,target) AND staff AND revoked_at IS NULL;
      END IF;
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_accounts',
             CASE WHEN enable THEN 'grant_role' ELSE 'revoke_role' END,target,role_code);
      RETURN 'ok';
    END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM portal.staff_invitations)
      THEN RAISE EXCEPTION 'Preserve the staff invitations and account history before downgrading'; END IF; END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.staff_invitations")
