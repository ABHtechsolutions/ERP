"""Require independent approval for privileged Staff role changes."""

from alembic import op

revision = "0045_privileged_staff_roles"
down_revision = "0044_management_analytics"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "request_privileged_role(uuid,uuid,text,boolean,text)",
    "privileged_role_queue()",
    "decide_privileged_role(uuid,boolean,text)",
)


def upgrade():
    op.execute("""CREATE TABLE portal.privileged_role_requests (
      institution_id uuid NOT NULL, id uuid NOT NULL, target_user uuid NOT NULL,
      target_role text NOT NULL CHECK(target_role IN ('management','user_admin')),
      enabled boolean NOT NULL, requested_by uuid NOT NULL, reason text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
      expires_at timestamptz NOT NULL DEFAULT (statement_timestamp()+interval '48 hours'),
      decision boolean, decided_by uuid, decision_reason text, decided_at timestamptz,
      PRIMARY KEY(institution_id,id),
      FOREIGN KEY(institution_id,target_user) REFERENCES portal.staff_profiles,
      FOREIGN KEY(institution_id,requested_by) REFERENCES portal.memberships,
      FOREIGN KEY(institution_id,decided_by) REFERENCES portal.memberships,
      CHECK(target_user<>requested_by),
      CHECK(decided_by IS NULL OR decided_by NOT IN (requested_by,target_user)),
      CHECK(num_nonnulls(decision,decided_by,decision_reason,decided_at) IN (0,4)),
      CHECK(length(btrim(reason)) BETWEEN 1 AND 4000),
      CHECK(decision_reason IS NULL OR length(btrim(decision_reason)) BETWEEN 1 AND 4000)
    )""")
    op.execute("ALTER TABLE portal.privileged_role_requests ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE INDEX pending_privileged_role_requests
      ON portal.privileged_role_requests(institution_id,target_user,target_role,expires_at) WHERE decision IS NULL""")
    op.execute("""CREATE FUNCTION portal.request_privileged_role(
      request_id uuid, target uuid, role_code text, enable boolean, explanation text
    ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; prior portal.privileged_role_requests%ROWTYPE;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='user_admin';
      IF NOT FOUND OR target=actor.user_id THEN RETURN 'missing'; END IF;
      IF role_code NOT IN ('management','user_admin') THEN RETURN 'invalid'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('privileged-roles:'||actor.institution_id,0));
      SELECT * INTO prior FROM portal.privileged_role_requests
        WHERE (institution_id,id)=(actor.institution_id,request_id);
      IF FOUND THEN
        IF (prior.target_user,prior.target_role,prior.enabled,prior.requested_by,prior.reason)=
          (target,role_code,enable,actor.user_id,explanation) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF NOT EXISTS (
        SELECT 1 FROM portal.staff_profiles p JOIN portal.memberships m USING(institution_id,user_id)
        JOIN portal.users u ON u.id=p.user_id
        WHERE (p.institution_id,p.user_id)=(actor.institution_id,target) AND p.active AND m.active AND u.active
      ) THEN RETURN 'missing'; END IF;
      IF enable=EXISTS (
        SELECT 1 FROM portal.staff_role_bindings b WHERE (b.institution_id,b.user_id,b.role)=
          (actor.institution_id,target,role_code) AND b.active
      ) OR EXISTS (
        SELECT 1 FROM portal.privileged_role_requests r WHERE (r.institution_id,r.target_user,r.target_role)=
          (actor.institution_id,target,role_code) AND r.decision IS NULL AND r.expires_at>clock_timestamp()
      ) THEN RETURN 'conflict'; END IF;
      INSERT INTO portal.privileged_role_requests
        (institution_id,id,target_user,target_role,enabled,requested_by,reason)
      VALUES(actor.institution_id,request_id,target,role_code,enable,actor.user_id,explanation);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'staff_access','request_privileged_role',
        request_id,(CASE WHEN enable THEN 'grant:' ELSE 'revoke:' END)||role_code);
      RETURN 'ok';
    END $$""")
    op.execute("""CREATE FUNCTION portal.privileged_role_queue()
      RETURNS TABLE(id uuid, target_user uuid, target_name text, target_role text, enabled boolean,
                    reason text, status text, expires_at timestamptz, may_decide boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.id,r.target_user,p.full_name,r.target_role,r.enabled,r.reason,
        CASE WHEN r.decision THEN 'approved' WHEN r.decision=false THEN 'rejected'
             WHEN r.expires_at<=statement_timestamp() THEN 'expired' ELSE 'pending' END,
        r.expires_at,me.role='management' AND me.user_id NOT IN (r.requested_by,r.target_user)
          AND r.decision IS NULL AND r.expires_at>statement_timestamp()
      FROM portal.staff_actor() me JOIN portal.privileged_role_requests r USING(institution_id)
      JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(r.institution_id,r.target_user)
      WHERE me.role IN ('management','user_admin')
      ORDER BY (r.decision IS NULL AND r.expires_at>statement_timestamp()) DESC,r.created_at DESC,r.id LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.decide_privileged_role(target uuid, approve boolean, explanation text)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
    DECLARE actor record; item portal.privileged_role_requests%ROWTYPE;
    BEGIN
      SELECT * INTO actor FROM portal.staff_actor() WHERE role='management';
      IF NOT FOUND THEN RETURN 'missing'; END IF;
      PERFORM pg_advisory_xact_lock(hashtextextended('privileged-roles:'||actor.institution_id,0));
      SELECT * INTO item FROM portal.privileged_role_requests
        WHERE (institution_id,id)=(actor.institution_id,target) FOR UPDATE;
      IF NOT FOUND OR actor.user_id IN (item.requested_by,item.target_user) THEN RETURN 'missing'; END IF;
      IF item.decision IS NOT NULL THEN
        IF (item.decision,item.decided_by,item.decision_reason)=(approve,actor.user_id,explanation)
          THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END IF;
      IF item.expires_at<=clock_timestamp() THEN RETURN 'conflict'; END IF;
      IF approve THEN
        PERFORM 1 FROM portal.staff_profiles p JOIN portal.memberships m USING(institution_id,user_id)
          JOIN portal.users u ON u.id=p.user_id
          WHERE (p.institution_id,p.user_id)=(actor.institution_id,item.target_user)
            AND p.active AND m.active AND u.active FOR UPDATE OF p;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        IF item.enabled THEN
          INSERT INTO portal.staff_role_bindings(institution_id,user_id,role,active)
          VALUES(actor.institution_id,item.target_user,item.target_role,true)
          ON CONFLICT(institution_id,user_id,role) DO UPDATE SET active=true WHERE NOT staff_role_bindings.active;
        ELSE
          IF NOT EXISTS (
            SELECT 1 FROM portal.staff_role_bindings b JOIN portal.staff_profiles p USING(institution_id,user_id)
            JOIN portal.memberships m USING(institution_id,user_id) JOIN portal.users u ON u.id=b.user_id
            WHERE b.institution_id=actor.institution_id AND b.role=item.target_role AND b.user_id<>item.target_user
              AND b.active AND p.active AND m.active AND u.active
          ) THEN RETURN 'conflict'; END IF;
          UPDATE portal.staff_role_bindings SET active=false
          WHERE (institution_id,user_id,role)=(actor.institution_id,item.target_user,item.target_role) AND active;
        END IF;
        IF NOT FOUND THEN RETURN 'conflict'; END IF;
        UPDATE portal.sessions SET revoked_at=clock_timestamp()
        WHERE (institution_id,user_id)=(actor.institution_id,item.target_user) AND staff AND revoked_at IS NULL;
      END IF;
      UPDATE portal.privileged_role_requests SET decision=approve,decision_reason=explanation,
        decided_by=actor.user_id,decided_at=clock_timestamp() WHERE (institution_id,id)=(actor.institution_id,target);
      INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
      VALUES(actor.institution_id,actor.user_id,actor.binding_id,actor.role,'staff_access','decide_privileged_role',
        target,CASE WHEN approve THEN 'approved' ELSE 'rejected' END);
      RETURN 'ok';
    END $$""")
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{function} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM portal.privileged_role_requests)
      THEN RAISE EXCEPTION 'Preserve privileged role approval records before downgrading'; END IF; END $$""")
    for function in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{function}")
    op.execute("DROP TABLE portal.privileged_role_requests")
