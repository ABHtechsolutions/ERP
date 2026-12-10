"""Manage program departments and sections without duplicating Student records."""

from alembic import op

revision = "0083_academic_sections"
down_revision = "0082_support_route_admin"
branch_labels = None
depends_on = None

FUNCTIONS = ("academic_departments()", "academic_program_structure()", "set_program_department(uuid,uuid)",
             "academic_sections()", "save_academic_section(uuid,uuid,integer,text,boolean)",
             "academic_section_students(uuid)", "assign_academic_section(uuid,uuid,boolean)")


def upgrade():
    op.execute("""CREATE TABLE portal.program_departments (
        institution_id uuid NOT NULL,program_id uuid NOT NULL,department_id uuid NOT NULL,
        PRIMARY KEY(institution_id,program_id),
        FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs,
        FOREIGN KEY(institution_id,department_id) REFERENCES portal.departments
      );
      CREATE TABLE portal.academic_sections (
        institution_id uuid NOT NULL,id uuid NOT NULL,program_id uuid NOT NULL,semester integer NOT NULL CHECK(semester BETWEEN 1 AND 32767),
        name text NOT NULL CHECK(length(btrim(name)) BETWEEN 1 AND 80),active boolean NOT NULL DEFAULT true,
        PRIMARY KEY(institution_id,id),UNIQUE(institution_id,program_id,semester,name),
        FOREIGN KEY(institution_id,program_id) REFERENCES portal.programs
      );
      CREATE TABLE portal.academic_section_students (
        institution_id uuid NOT NULL,student_id uuid NOT NULL,section_id uuid NOT NULL,
        PRIMARY KEY(institution_id,student_id),
        FOREIGN KEY(institution_id,student_id) REFERENCES portal.students,
        FOREIGN KEY(institution_id,section_id) REFERENCES portal.academic_sections
      );
    """)
    for table in ("program_departments", "academic_sections", "academic_section_students"):
        op.execute(f"ALTER TABLE portal.{table} ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE FUNCTION portal.academic_departments()
      RETURNS TABLE(id uuid,name text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT d.id,d.name FROM portal.staff_actor() me JOIN portal.departments d USING(institution_id)
      WHERE me.role='management' ORDER BY d.name,d.id
    $$""")
    op.execute("""CREATE FUNCTION portal.academic_program_structure()
      RETURNS TABLE(program_id uuid,program text,department_id uuid,department text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT p.id,p.name,d.id,d.name FROM portal.staff_actor() me JOIN portal.programs p USING(institution_id)
      LEFT JOIN portal.program_departments x ON (x.institution_id,x.program_id)=(p.institution_id,p.id)
      LEFT JOIN portal.departments d ON (d.institution_id,d.id)=(x.institution_id,x.department_id)
      WHERE me.role='management' OR me.role='academic_coordinator' AND EXISTS (
        SELECT 1 FROM portal.staff_department_scope sc
        WHERE (sc.institution_id,sc.user_id,sc.binding_id,sc.department_id)=
          (me.institution_id,me.user_id,me.binding_id,d.id))
      ORDER BY p.name,p.id
    $$""")
    op.execute("""CREATE FUNCTION portal.set_program_department(program uuid,department uuid)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; previous uuid;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='management';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        IF NOT EXISTS(SELECT 1 FROM portal.programs WHERE (institution_id,id)=(me.institution_id,program))
          OR department IS NOT NULL AND NOT EXISTS(
            SELECT 1 FROM portal.departments WHERE (institution_id,id)=(me.institution_id,department))
          THEN RETURN 'missing'; END IF;
        SELECT department_id INTO previous FROM portal.program_departments WHERE (institution_id,program_id)=(me.institution_id,program);
        IF previous IS NOT DISTINCT FROM department THEN RETURN 'ok'; END IF;
        IF department IS NULL THEN
          DELETE FROM portal.program_departments WHERE (institution_id,program_id)=(me.institution_id,program);
        ELSE
          INSERT INTO portal.program_departments VALUES(me.institution_id,program,department)
          ON CONFLICT(institution_id,program_id) DO UPDATE SET department_id=excluded.department_id;
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,before_state,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic','program_department',program,previous::text,department::text);
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.academic_sections()
      RETURNS TABLE(id uuid,program_id uuid,program text,semester integer,name text,active boolean,students bigint)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.program_id,p.program,s.semester,s.name,s.active,
        (SELECT count(*) FROM portal.academic_section_students x WHERE (x.institution_id,x.section_id)=(me.institution_id,s.id))
      FROM portal.staff_actor() me JOIN portal.academic_sections s USING(institution_id)
      JOIN portal.academic_program_structure() p ON p.program_id=s.program_id
      WHERE me.role IN ('management','academic_coordinator')
      ORDER BY p.program,s.semester,s.name,s.id
    $$""")
    op.execute("""CREATE FUNCTION portal.save_academic_section(target uuid,program uuid,term integer,label text,enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; prior portal.academic_sections%ROWTYPE;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='academic_coordinator';
        IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM portal.academic_program_structure() WHERE program_id=$2)
          THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        SELECT * INTO prior FROM portal.academic_sections WHERE (institution_id,id)=(me.institution_id,target);
        IF FOUND THEN
          IF (prior.program_id,prior.semester,prior.name)<>(program,term,label) THEN RETURN 'conflict'; END IF;
          IF prior.active=enabled THEN RETURN 'ok'; END IF;
          UPDATE portal.academic_sections SET active=enabled WHERE (institution_id,id)=(me.institution_id,target);
        ELSE
          INSERT INTO portal.academic_sections VALUES(me.institution_id,target,program,term,label,enabled) ON CONFLICT DO NOTHING;
          IF NOT FOUND THEN RETURN 'conflict'; END IF;
        END IF;
        INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
        VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic','section',target,enabled::text);
        RETURN 'ok';
      END $$""")
    op.execute("""CREATE FUNCTION portal.academic_section_students(target uuid)
      RETURNS TABLE(student_id uuid,name text,roll_number text,assigned boolean,current_section text)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT s.id,s.full_name,s.roll_number,coalesce(x.section_id=target,false),other.name
      FROM portal.staff_actor() me JOIN portal.academic_sections() section ON section.id=target
      JOIN portal.students s ON (s.institution_id,s.program_id,s.semester)=(me.institution_id,section.program_id,section.semester)
      LEFT JOIN portal.academic_section_students x ON (x.institution_id,x.student_id)=(s.institution_id,s.id)
      LEFT JOIN portal.academic_sections other ON (other.institution_id,other.id)=(x.institution_id,x.section_id)
      WHERE me.role='academic_coordinator' ORDER BY s.roll_number,s.id
    $$""")
    op.execute("""CREATE FUNCTION portal.assign_academic_section(target uuid,student uuid,enabled boolean)
      RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      DECLARE me record; changed boolean;
      BEGIN
        SELECT * INTO me FROM portal.staff_actor() WHERE role='academic_coordinator';
        IF NOT FOUND THEN RETURN 'missing'; END IF;
        PERFORM 1 FROM portal.institutions WHERE id=me.institution_id FOR UPDATE;
        IF NOT EXISTS(SELECT 1 FROM portal.academic_section_students(target) WHERE student_id=student)
          OR enabled AND NOT EXISTS(SELECT 1 FROM portal.academic_sections() WHERE id=target AND active)
          THEN RETURN 'missing'; END IF;
        IF enabled THEN
          INSERT INTO portal.academic_section_students VALUES(me.institution_id,student,target)
          ON CONFLICT(institution_id,student_id) DO UPDATE SET section_id=excluded.section_id
          WHERE academic_section_students.section_id<>excluded.section_id;
        ELSE
          DELETE FROM portal.academic_section_students WHERE (institution_id,student_id,section_id)=(me.institution_id,student,target);
        END IF;
        changed:=FOUND;
        IF changed THEN
          INSERT INTO portal.staff_audit_events(institution_id,actor_id,binding_id,role,module,action,record_id,after_state)
          VALUES(me.institution_id,me.user_id,me.binding_id,me.role,'academic','section_membership',student,
            CASE WHEN enabled THEN target::text ELSE 'removed' END);
        END IF;
        RETURN 'ok';
      END $$""")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION portal.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION portal.{signature} TO portal_app")


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM portal.academic_sections) OR EXISTS(SELECT 1 FROM portal.program_departments)
      THEN RAISE EXCEPTION 'Preserve academic structure before downgrading'; END IF;
    END $$""")
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION portal.{signature}")
    op.execute("DROP TABLE portal.academic_section_students,portal.academic_sections,portal.program_departments")
