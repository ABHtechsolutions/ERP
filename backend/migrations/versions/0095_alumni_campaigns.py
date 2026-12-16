"""Extend reviewed campus participation to alumni mentorship campaigns."""
from alembic import op
from sqlalchemy import text
revision="0095_alumni_campaigns"
down_revision="0094_alumni_community"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("ALTER TABLE portal.campus_activities DROP CONSTRAINT campus_activities_kind_check, ADD CONSTRAINT campus_activities_kind_check CHECK(kind IN ('event','club','mentorship'))")
    definition=op.get_bind().execute(text("SELECT pg_get_functiondef('portal.review_campus_participation(uuid,text,text)'::regprocedure)")).scalar_one()
    assert "a.kind='club'" in definition and "a.kind='event'" in definition
    op.execute(definition.replace("a.kind='club'","a.kind IN ('club','mentorship')").replace("a.kind='event'","a.kind IN ('event','mentorship')"))
    op.execute("""CREATE FUNCTION portal.campus_activity_review_records() RETURNS SETOF jsonb
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT to_jsonb(p)||jsonb_build_object('title',a.title,'kind',a.kind,'starts_at',a.starts_at,'ends_at',a.ends_at)
        FROM portal.campus_activity_queue() p JOIN portal.campus_activities a
          ON (a.institution_id,a.id)=(p.institution_id,p.activity_id)
      $$;
      REVOKE ALL ON FUNCTION portal.campus_activity_review_records() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION portal.campus_activity_review_records() TO portal_app;
    """)

def downgrade():
    raise RuntimeError('Preserve mentorship campaign participation')
