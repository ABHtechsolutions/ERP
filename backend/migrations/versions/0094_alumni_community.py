"""Reviewed alumni profiles, moderated community/referrals and mentorship campaigns."""
from alembic import op
revision="0094_alumni_community"
down_revision="0093_scholarship_applications"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE TABLE portal.alumni_profiles(
      institution_id uuid NOT NULL,user_id uuid NOT NULL,headline text NOT NULL CHECK(length(headline)<=200),
      bio text NOT NULL CHECK(length(bio)<=2000),career text NOT NULL CHECK(length(career)<=500),
      visible boolean NOT NULL DEFAULT false,status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected')),
      reviewed_by uuid,note text,PRIMARY KEY(institution_id,user_id),
      FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
      FOREIGN KEY(institution_id,reviewed_by) REFERENCES portal.memberships,
      CHECK(reviewed_by IS NULL OR reviewed_by<>user_id));
      CREATE TABLE portal.alumni_posts(
      institution_id uuid NOT NULL,id uuid NOT NULL,user_id uuid NOT NULL,
      kind text NOT NULL CHECK(kind IN ('community','referral')),body text NOT NULL CHECK(length(btrim(body)) BETWEEN 5 AND 4000),
      status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','published','rejected')),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewed_by uuid,note text,
      PRIMARY KEY(institution_id,id),FOREIGN KEY(institution_id,user_id) REFERENCES portal.alumni_profiles,
      FOREIGN KEY(institution_id,reviewed_by) REFERENCES portal.memberships,CHECK(reviewed_by IS NULL OR reviewed_by<>user_id));
      ALTER TABLE portal.alumni_profiles ENABLE ROW LEVEL SECURITY;
      ALTER TABLE portal.alumni_posts ENABLE ROW LEVEL SECURITY;
      GRANT SELECT ON portal.alumni_profiles,portal.alumni_posts TO portal_app;
      CREATE POLICY profile_directory ON portal.alumni_profiles FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND
        (user_id=nullif(current_setting('portal.user_id',true),'')::uuid OR (visible AND status='approved')));
      CREATE POLICY alumni_community ON portal.alumni_posts FOR SELECT TO portal_app USING(
        institution_id=nullif(current_setting('portal.institution_id',true),'')::uuid AND
        (user_id=nullif(current_setting('portal.user_id',true),'')::uuid OR (status='published' AND EXISTS(
          SELECT 1 FROM portal.alumni_profiles p WHERE (p.institution_id,p.user_id)=(alumni_posts.institution_id,alumni_posts.user_id) AND p.visible AND p.status='approved'))));
      CREATE FUNCTION portal.save_alumni_profile(headline text,bio text,career text,visible boolean) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;
      BEGIN
        IF NOT EXISTS(SELECT 1 FROM portal.students WHERE (institution_id,user_id)=(campus,actor)) THEN RETURN 'missing'; END IF;
        INSERT INTO portal.alumni_profiles(institution_id,user_id,headline,bio,career,visible) VALUES(campus,actor,headline,bio,career,visible)
          ON CONFLICT(institution_id,user_id) DO UPDATE SET headline=EXCLUDED.headline,bio=EXCLUDED.bio,career=EXCLUDED.career,
          visible=EXCLUDED.visible,status='pending',reviewed_by=NULL,note=NULL;
        RETURN 'ok';
      END $$;
      CREATE FUNCTION portal.submit_alumni_post(operation uuid,kind text,body text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid:=nullif(current_setting('portal.institution_id',true),'')::uuid;
      actor uuid:=nullif(current_setting('portal.user_id',true),'')::uuid;p portal.alumni_posts%ROWTYPE;
      BEGIN
        IF NOT EXISTS(SELECT 1 FROM portal.alumni_profiles WHERE (institution_id,user_id)=(campus,actor) AND status='approved' AND visible) THEN RETURN 'missing'; END IF;
        INSERT INTO portal.alumni_posts(institution_id,id,user_id,kind,body) VALUES(campus,operation,actor,kind,body) ON CONFLICT DO NOTHING;
        IF FOUND THEN RETURN 'ok'; END IF;
        SELECT * INTO p FROM portal.alumni_posts WHERE (institution_id,id)=(campus,operation);
        IF (p.user_id,p.kind,p.body)=(actor,kind,body) THEN RETURN 'ok'; END IF;
        RETURN 'conflict';
      END $$;
      CREATE FUNCTION portal.alumni_review_queue() RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT jsonb_build_object('profiles',coalesce((SELECT jsonb_agg(to_jsonb(p)) FROM portal.alumni_profiles p
            WHERE p.institution_id=me.institution_id),'[]'::jsonb),
          'posts',coalesce((SELECT jsonb_agg(to_jsonb(p)) FROM portal.alumni_posts p WHERE p.institution_id=me.institution_id),'[]'::jsonb))
        FROM portal.staff_actor() me WHERE me.role IN ('management','user_admin')
      $$;
      CREATE FUNCTION portal.review_alumni_record(target uuid,profile boolean,approve boolean,reason text) RETURNS text
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record;before_status text;next_status text;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role IN ('management','user_admin');
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        IF profile THEN
          SELECT status INTO before_status FROM portal.alumni_profiles WHERE (institution_id,user_id)=(me.institution_id,target) AND user_id<>me.user_id FOR UPDATE;
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          next_status:=CASE WHEN approve THEN 'approved' ELSE 'rejected' END;
          IF before_status<>'pending' THEN RETURN 'conflict'; END IF;
          IF approve AND (NOT EXISTS(SELECT 1 FROM portal.graduation_clearances WHERE (institution_id,user_id)=(me.institution_id,target)) OR
            EXISTS(SELECT 1 FROM portal.graduation_clearances WHERE (institution_id,user_id)=(me.institution_id,target) AND status<>'cleared')) THEN RETURN 'conflict'; END IF;
          UPDATE portal.alumni_profiles SET status=next_status,reviewed_by=me.user_id,note=reason WHERE (institution_id,user_id)=(me.institution_id,target);
        ELSE
          SELECT status INTO before_status FROM portal.alumni_posts WHERE (institution_id,id)=(me.institution_id,target) AND user_id<>me.user_id FOR UPDATE;
          IF NOT FOUND THEN RETURN 'missing'; END IF;
          next_status:=CASE WHEN approve THEN 'published' ELSE 'rejected' END;
          IF before_status<>'pending' THEN RETURN 'conflict'; END IF;
          UPDATE portal.alumni_posts SET status=next_status,reviewed_by=me.user_id,note=reason WHERE (institution_id,id)=(me.institution_id,target);
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'alumni',CASE WHEN profile THEN 'profile_review' ELSE 'post_review' END,target,before_status,next_status);
        RETURN 'ok';
      END $$;
    """)
    for fn in ('save_alumni_profile(text,text,text,boolean)','submit_alumni_post(uuid,text,text)',
      'alumni_review_queue()','review_alumni_record(uuid,boolean,boolean,text)'):
        op.execute(f'REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC')
        op.execute(f'GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app')

def downgrade():
    raise RuntimeError('Preserve alumni profile and moderation history')
