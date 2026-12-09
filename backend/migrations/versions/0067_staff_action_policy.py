"""Allow Management to restrict selected Staff actions with independent approval."""

from alembic import op

revision = "0067_staff_action_policy"
down_revision = "0066_student_campus"
branch_labels = None
depends_on = None

FUNCTIONS = (
    "staff_action_allowed(text)", "staff_action_requests()",
    "request_staff_action(uuid,text,text,boolean,text)", "decide_staff_action(uuid,boolean,text)",
)


def upgrade():
    op.execute("""
      CREATE TABLE portal.staff_action_requests (
        institution_id uuid REFERENCES portal.institutions, id uuid,
        role text NOT NULL,
        capability text NOT NULL CHECK (capability IN ('targeted_notices','staff_invitation','report_export')),
        blocked boolean NOT NULL, requested_by uuid NOT NULL, reason text NOT NULL,
        state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected')),
        decided_by uuid, decision_note text, decided_at timestamptz,
        requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id),
        FOREIGN KEY(institution_id,requested_by) REFERENCES portal.memberships,
        FOREIGN KEY(institution_id,decided_by) REFERENCES portal.memberships,
        CHECK (decided_by IS NULL OR decided_by<>requested_by)
      );
      ALTER TABLE portal.staff_action_requests ENABLE ROW LEVEL SECURITY;
      CREATE UNIQUE INDEX staff_action_one_pending ON portal.staff_action_requests(institution_id,role,capability)
        WHERE state='pending';
      CREATE INDEX staff_action_effective ON portal.staff_action_requests(institution_id,role,capability,decided_at DESC,id DESC)
        WHERE state='approved';
    """)
    op.execute("""CREATE FUNCTION portal.staff_action_allowed(action text) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT coalesce((
        SELECT NOT p.blocked FROM portal.staff_action_requests p
        WHERE (p.institution_id,p.role,p.capability)=(me.institution_id,me.role,action)
          AND p.state='approved'
        ORDER BY p.decided_at DESC,p.id DESC LIMIT 1
      ),true) FROM portal.staff_actor() me
    $$""")
    op.execute("""CREATE FUNCTION portal.staff_action_requests()
      RETURNS TABLE(id uuid,role text,capability text,blocked boolean,state text,reason text,decision_note text,
                    may_decide boolean,requested_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT r.id,r.role,r.capability,r.blocked,r.state,r.reason,r.decision_note,
        r.state='pending' AND r.requested_by<>me.user_id,r.requested_at
      FROM portal.staff_actor() me JOIN portal.staff_action_requests r USING(institution_id)
      WHERE me.role='management'
      ORDER BY (r.state='pending') DESC,r.requested_at DESC,r.id LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.request_staff_action(target uuid,target_role text,action text,
                                                             restrict_action boolean,note text) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO portal.staff_action_requests(institution_id,id,role,capability,blocked,requested_by,reason)
        VALUES(me.institution_id,target,target_role,action,restrict_action,me.user_id,note)
        ON CONFLICT DO NOTHING;
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_access','action_policy_requested',target,action);
        RETURN true;
      END $$""")
    op.execute("""CREATE FUNCTION portal.decide_staff_action(target uuid,approve boolean,note text) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; outcome text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN false; END IF;
        UPDATE portal.staff_action_requests SET state=CASE WHEN approve THEN 'approved' ELSE 'rejected' END,
          decided_by=me.user_id,decision_note=note,decided_at=clock_timestamp()
        WHERE (institution_id,id)=(me.institution_id,target) AND state='pending' AND requested_by<>me.user_id
        RETURNING state INTO outcome;
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'staff_access','action_policy_decided',target,outcome);
        RETURN true;
      END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM portal.staff_action_requests)
      THEN RAISE EXCEPTION 'Preserve Staff action policy history before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.staff_action_requests")
