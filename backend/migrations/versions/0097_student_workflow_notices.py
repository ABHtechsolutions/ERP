"""Deliver transactional workflow notifications without exposing another Student's records."""
from alembic import op
from sqlalchemy import text
revision="0097_student_workflow_notices"
down_revision="0096_student_registration"
branch_labels=None
depends_on=None

def upgrade():
    definition=op.get_bind().execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='portal.notifications'::regclass AND conname='notifications_check'")).scalar_one()
    assert definition.startswith('CHECK (') and definition.endswith(')')
    expression=definition[7:-1]
    op.execute('ALTER TABLE portal.notifications DROP CONSTRAINT notifications_check')
    op.execute("ALTER TABLE portal.notifications ADD CONSTRAINT notifications_check CHECK (("+expression+") OR (kind IN ('campus_update','mentor_update','scholarship_update','registration_update','alumni_update') AND record_id IS NOT NULL AND num_nonnulls(assignment_id,leave_request_id)=0))")
    op.execute("""CREATE FUNCTION portal.student_workflow_notice() RETURNS trigger
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE target uuid;notice_kind text;state text;body jsonb;
      BEGIN
        body:=to_jsonb(NEW);
        IF TG_OP='UPDATE' AND to_jsonb(OLD)=body THEN RETURN NEW; END IF;
        target:=coalesce((body->>'id')::uuid,(body->>'user_id')::uuid);
        state:=coalesce(body->>'status','updated');
        notice_kind:=CASE TG_TABLE_NAME WHEN 'campus_participations' THEN 'campus_update'
          WHEN 'mentor_bookings' THEN 'mentor_update' WHEN 'scholarship_applications' THEN 'scholarship_update'
          WHEN 'registration_requests' THEN 'registration_update' ELSE 'alumni_update' END;
        INSERT INTO portal.notifications(institution_id,user_id,event_key,kind,record_id)
          VALUES(NEW.institution_id,NEW.user_id,md5(TG_TABLE_NAME||':'||target||':'||state||':'||coalesce(body->>'note',''))::uuid,notice_kind,target)
          ON CONFLICT DO NOTHING;
        RETURN NEW;
      END $$;
      REVOKE ALL ON FUNCTION portal.student_workflow_notice() FROM PUBLIC;
    """)
    for table in ('campus_participations','mentor_bookings','scholarship_applications','registration_requests','alumni_profiles','alumni_posts'):
        op.execute(f'CREATE TRIGGER student_workflow_notice AFTER INSERT OR UPDATE ON portal.{table} FOR EACH ROW EXECUTE FUNCTION portal.student_workflow_notice()')

def downgrade():
    raise RuntimeError('Preserve transactional notification history')
