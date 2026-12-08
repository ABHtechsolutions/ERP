"""Add institution-scoped library, career, alumni, and private chat records."""

from alembic import op

revision = "0066_student_campus"
down_revision = "0065_quiz_authoring_scope"
branch_labels = None
depends_on = None

TENANT = "nullif(current_setting('portal.institution_id',true),'')::uuid"
ACTOR = "nullif(current_setting('portal.user_id',true),'')::uuid"
CATALOGS = ("library_books", "library_resources", "career_openings", "alumni_contacts")
PERSONAL = (
    "library_loans", "library_reservations", "career_profiles", "career_applications",
    "career_interviews", "career_offers", "graduation_clearances", "alumni_requests",
)
TABLES = (*CATALOGS, *PERSONAL, "student_chat_messages")


def upgrade():
    op.execute("""
      CREATE TABLE portal.library_books (
        institution_id uuid REFERENCES portal.institutions, id uuid DEFAULT gen_random_uuid(),
        title text NOT NULL, author text NOT NULL, isbn text NOT NULL, shelf text NOT NULL,
        copies integer NOT NULL CHECK (copies>0), PRIMARY KEY(institution_id,id), UNIQUE(institution_id,isbn)
      );
      CREATE TABLE portal.library_resources (
        institution_id uuid REFERENCES portal.institutions, id uuid DEFAULT gen_random_uuid(),
        title text NOT NULL, description text NOT NULL, url text NOT NULL CHECK (url ~ '^https://'),
        PRIMARY KEY(institution_id,id)
      );
      CREATE TABLE portal.career_openings (
        institution_id uuid REFERENCES portal.institutions, id uuid DEFAULT gen_random_uuid(),
        company text NOT NULL, title text NOT NULL, kind text NOT NULL CHECK (kind IN ('internship','placement')),
        location text NOT NULL, pay text NOT NULL, description text NOT NULL, closes_at timestamptz NOT NULL,
        min_cgpa numeric(5,2) NOT NULL CHECK (min_cgpa>=0), PRIMARY KEY(institution_id,id)
      );
      CREATE TABLE portal.alumni_contacts (
        institution_id uuid REFERENCES portal.institutions, id uuid DEFAULT gen_random_uuid(),
        name text NOT NULL, department text NOT NULL, about text NOT NULL, active boolean NOT NULL DEFAULT true,
        PRIMARY KEY(institution_id,id)
      );
      CREATE TABLE portal.library_loans (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, book_id uuid NOT NULL,
        due_on date NOT NULL, returned_at timestamptz, renewals integer NOT NULL DEFAULT 0 CHECK (renewals BETWEEN 0 AND 2),
        PRIMARY KEY(institution_id,id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,book_id) REFERENCES portal.library_books
      );
      CREATE INDEX library_active_loans ON portal.library_loans(institution_id,book_id) WHERE returned_at IS NULL;
      CREATE TABLE portal.library_reservations (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, book_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id,book_id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,book_id) REFERENCES portal.library_books
      );
      CREATE TABLE portal.career_profiles (
        institution_id uuid, user_id uuid, headline text NOT NULL, skills text NOT NULL,
        projects text NOT NULL, links text NOT NULL, PRIMARY KEY(institution_id,user_id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id)
      );
      CREATE TABLE portal.career_applications (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, opening_id uuid NOT NULL,
        status text NOT NULL DEFAULT 'applied' CHECK (status IN ('applied','shortlisted','rejected','offered','accepted','declined')),
        applied_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id,opening_id), UNIQUE(institution_id,id,user_id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,opening_id) REFERENCES portal.career_openings
      );
      CREATE TABLE portal.career_interviews (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, application_id uuid NOT NULL,
        starts_at timestamptz NOT NULL, mode text NOT NULL, place text NOT NULL, PRIMARY KEY(institution_id,id),
        FOREIGN KEY(institution_id,application_id,user_id) REFERENCES portal.career_applications(institution_id,id,user_id)
      );
      CREATE TABLE portal.career_offers (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, application_id uuid NOT NULL,
        pay text NOT NULL, respond_by date NOT NULL,
        status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','declined')),
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,application_id),
        FOREIGN KEY(institution_id,application_id,user_id) REFERENCES portal.career_applications(institution_id,id,user_id)
      );
      CREATE TABLE portal.graduation_clearances (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
        department text NOT NULL, status text NOT NULL CHECK (status IN ('pending','cleared','blocked')), note text,
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id,department),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id)
      );
      CREATE TABLE portal.alumni_requests (
        institution_id uuid, id uuid DEFAULT gen_random_uuid(), user_id uuid NOT NULL, contact_id uuid NOT NULL,
        message text NOT NULL CHECK (char_length(btrim(message)) BETWEEN 1 AND 2000),
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id), UNIQUE(institution_id,user_id,contact_id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,contact_id) REFERENCES portal.alumni_contacts
      );
      CREATE TABLE portal.student_chat_messages (
        institution_id uuid, id uuid, user_id uuid NOT NULL, staff_id uuid NOT NULL,
        from_student boolean NOT NULL, body text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 2000),
        sent_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(institution_id,id),
        FOREIGN KEY(institution_id,user_id) REFERENCES portal.students(institution_id,user_id),
        FOREIGN KEY(institution_id,staff_id) REFERENCES portal.staff_profiles(institution_id,user_id),
        CHECK (user_id<>staff_id)
      );
      CREATE INDEX student_chat_thread ON portal.student_chat_messages(institution_id,user_id,staff_id,sent_at,id)
    """)
    for table in TABLES:
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    for table in (*CATALOGS, *PERSONAL):
        owner = f"AND user_id={ACTOR}" if table in PERSONAL else ""
        op.execute(f"CREATE POLICY own_read ON portal.{table} FOR SELECT TO portal_app USING (institution_id={TENANT} {owner})")
        op.execute(f"GRANT SELECT ON portal.{table} TO portal_app")
    campus_functions()


def campus_functions():
    op.execute(f"""CREATE FUNCTION portal.library_availability() RETURNS TABLE(book_id uuid, available bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
        SELECT book.id,greatest(book.copies-count(loan.id),0)
        FROM portal.library_books book LEFT JOIN portal.library_loans loan
          ON (loan.institution_id,loan.book_id)=(book.institution_id,book.id) AND loan.returned_at IS NULL
        WHERE book.institution_id={TENANT} GROUP BY book.id,book.copies
      $$""")
    op.execute(f"""CREATE FUNCTION portal.student_campus_write(operation text,target uuid,detail text) RETURNS boolean
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE campus uuid := {TENANT}; actor uuid := {ACTOR}; application uuid;
      BEGIN
        IF NOT EXISTS (SELECT 1 FROM portal.students WHERE institution_id=campus AND user_id=actor) THEN RETURN false; END IF;
        CASE operation
        WHEN 'reserve' THEN
          INSERT INTO portal.library_reservations(institution_id,user_id,book_id)
          SELECT campus,actor,b.id FROM portal.library_books b WHERE b.institution_id=campus AND b.id=target
            AND NOT EXISTS(SELECT 1 FROM portal.library_loans
              WHERE institution_id=campus AND user_id=actor AND book_id=target AND returned_at IS NULL)
          ON CONFLICT(institution_id,user_id,book_id) DO NOTHING;
        WHEN 'cancel' THEN
          DELETE FROM portal.library_reservations WHERE institution_id=campus AND user_id=actor AND id=target;
        WHEN 'renew' THEN
          UPDATE portal.library_loans SET due_on=due_on+14,renewals=renewals+1
          WHERE institution_id=campus AND user_id=actor AND id=target
            AND returned_at IS NULL AND due_on>=CURRENT_DATE AND renewals<2
            AND NOT EXISTS(SELECT 1 FROM portal.library_reservations r
              WHERE (r.institution_id,r.book_id)=(campus,library_loans.book_id) AND r.user_id<>actor);
        WHEN 'apply' THEN
          INSERT INTO portal.career_applications(institution_id,user_id,opening_id)
          SELECT campus,actor,o.id FROM portal.career_openings o
          WHERE o.institution_id=campus AND o.id=target AND o.closes_at>statement_timestamp()
            AND (o.min_cgpa=0 OR (SELECT r.cgpa FROM portal.term_results r WHERE r.institution_id=campus
              AND r.user_id=actor AND r.published_at<=statement_timestamp()
              ORDER BY r.published_at DESC,r.version DESC,r.id DESC LIMIT 1)>=o.min_cgpa)
          ON CONFLICT(institution_id,user_id,opening_id) DO NOTHING;
        WHEN 'respond' THEN
          IF detail NOT IN ('accepted','declined') THEN RETURN false; END IF;
          UPDATE portal.career_offers SET status=detail WHERE institution_id=campus AND user_id=actor AND id=target
            AND status='open' AND respond_by>=CURRENT_DATE RETURNING application_id INTO application;
          IF NOT FOUND THEN RETURN false; END IF;
          UPDATE portal.career_applications SET status=detail WHERE institution_id=campus AND user_id=actor AND id=application;
        WHEN 'alumni' THEN
          INSERT INTO portal.alumni_requests(institution_id,user_id,contact_id,message)
          SELECT campus,actor,m.id,btrim(detail) FROM portal.alumni_contacts m
          WHERE m.institution_id=campus AND m.id=target AND m.active
          ON CONFLICT(institution_id,user_id,contact_id) DO NOTHING;
        ELSE RETURN false;
        END CASE;
        RETURN FOUND;
      END $$""")
    op.execute(f"""CREATE FUNCTION portal.save_career_profile(headline text,skills text,projects text,links text)
      RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
        INSERT INTO portal.career_profiles AS p (institution_id,user_id,headline,skills,projects,links)
        SELECT s.institution_id,s.user_id,$1,$2,$3,$4 FROM portal.students s
        WHERE s.institution_id={TENANT} AND s.user_id={ACTOR}
        ON CONFLICT(institution_id,user_id) DO UPDATE SET headline=EXCLUDED.headline,skills=EXCLUDED.skills,
          projects=EXCLUDED.projects,links=EXCLUDED.links
      $$""")
    chat_functions()
    for fn in (
        "library_availability()", "student_campus_write(text,uuid,text)", "save_career_profile(text,text,text,text)",
        "campus_chat_contacts()", "campus_chat_thread(uuid)", "campus_send_message(uuid,uuid,text)",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION portal.{fn} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{fn} TO portal_app")


def chat_functions():
    op.execute(f"""CREATE FUNCTION portal.campus_chat_scope()
      RETURNS TABLE(campus uuid, learner uuid, staff uuid, direction boolean, contact uuid, name text, role text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      WITH scope AS (
        SELECT x.institution_id,x.student_user_id,x.user_id,b.id AS binding,b.role
        FROM portal.staff_mentee_scope x JOIN portal.staff_role_bindings b
          ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
        WHERE x.institution_id={TENANT} AND b.active AND b.role='mentor'
        UNION
        SELECT x.institution_id,e.user_id,x.user_id,b.id,b.role
        FROM portal.staff_offering_scope x JOIN portal.staff_role_bindings b
          ON (b.institution_id,b.user_id,b.id)=(x.institution_id,x.user_id,x.binding_id)
        JOIN portal.course_offerings o ON (o.institution_id,o.id)=(x.institution_id,x.offering_id) AND o.published
        JOIN portal.enrollments e ON (e.institution_id,e.offering_id)=(o.institution_id,o.id)
        WHERE x.institution_id={TENANT} AND b.active AND b.role IN ('professor','assistant_professor')
      ), selected AS (SELECT * FROM portal.staff_actor())
      SELECT x.institution_id,x.student_user_id,x.user_id,true,x.user_id,p.full_name,x.role
      FROM scope x JOIN portal.staff_profiles p ON (p.institution_id,p.user_id)=(x.institution_id,x.user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(p.institution_id,p.user_id)
      JOIN portal.users u ON u.id=p.user_id
      WHERE x.student_user_id={ACTOR} AND x.user_id<>x.student_user_id AND p.active AND m.active AND u.active
        AND nullif(current_setting('portal.staff_session',true),'') IS NULL
      UNION
      SELECT x.institution_id,x.student_user_id,x.user_id,false,x.student_user_id,s.full_name,'student'
      FROM scope x JOIN selected me ON (me.institution_id,me.user_id,me.binding_id)=(x.institution_id,x.user_id,x.binding)
      JOIN portal.students s ON (s.institution_id,s.user_id)=(x.institution_id,x.student_user_id)
      JOIN portal.memberships m ON (m.institution_id,m.user_id)=(s.institution_id,s.user_id)
      JOIN portal.users u ON u.id=s.user_id
      WHERE x.user_id<>x.student_user_id AND m.active AND u.active
      $$""")
    op.execute("REVOKE ALL ON FUNCTION portal.campus_chat_scope() FROM PUBLIC")
    op.execute("""CREATE FUNCTION portal.campus_chat_contacts()
      RETURNS TABLE(id uuid,name text,roles text[])
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.contact,s.name,array_agg(DISTINCT s.role ORDER BY s.role)
      FROM portal.campus_chat_scope() s GROUP BY s.contact,s.name ORDER BY s.name,s.contact
    $$""")
    op.execute("""CREATE FUNCTION portal.campus_chat_thread(target uuid)
      RETURNS TABLE(id uuid,from_student boolean,body text,sent_at timestamptz)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT m.id,m.from_student,m.body,m.sent_at FROM portal.student_chat_messages m
      WHERE EXISTS (SELECT 1 FROM portal.campus_chat_scope() s WHERE s.contact=target
        AND (s.campus,s.learner,s.staff)=(m.institution_id,m.user_id,m.staff_id))
      ORDER BY m.sent_at DESC,m.id DESC LIMIT 100
    $$""")
    op.execute("""CREATE FUNCTION portal.campus_send_message(target uuid,message_id uuid,message_body text)
      RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE scope record;
      BEGIN
        SELECT * INTO scope FROM portal.campus_chat_scope() WHERE contact=target LIMIT 1;
        IF NOT FOUND THEN RETURN false; END IF;
        INSERT INTO portal.student_chat_messages(institution_id,id,user_id,staff_id,from_student,body)
        VALUES(scope.campus,message_id,scope.learner,scope.staff,scope.direction,btrim(message_body))
        ON CONFLICT DO NOTHING;
        RETURN FOUND OR EXISTS(SELECT 1 FROM portal.student_chat_messages
          WHERE (institution_id,id,user_id,staff_id,from_student,body)=
            (scope.campus,message_id,scope.learner,scope.staff,scope.direction,btrim(message_body)));
      END $$""")


def downgrade():
    for fn in (
        "campus_send_message(uuid,uuid,text)", "campus_chat_thread(uuid)", "campus_chat_contacts()",
        "campus_chat_scope()", "save_career_profile(text,text,text,text)", "student_campus_write(text,uuid,text)",
        "library_availability()",
    ):
        op.execute(f"DROP FUNCTION portal.{fn}")
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE portal.{table}")
