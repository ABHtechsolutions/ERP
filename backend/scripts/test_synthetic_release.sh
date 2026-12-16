#!/usr/bin/env bash
# Disposable local PostgreSQL checks. Does not use any existing database URL.
set -euo pipefail
umask 077
# Native Postgres.app/Homebrew installations are often absent from IDE PATH.
if ! command -v initdb >/dev/null; then
  for task_pg_bin in /Applications/Postgres.app/Contents/Versions/latest/bin /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin; do
    if test -x "$task_pg_bin/initdb"; then export PATH="$task_pg_bin:$PATH"; break; fi
  done
fi
for program in initdb pg_ctl psql createdb pg_dump pg_restore; do
  command -v "$program" >/dev/null || { echo "Install native PostgreSQL tools: missing $program"; exit 1; }
done
backend=$(cd "$(dirname "$0")/.." && pwd)
python_bin=${PYTHON:-"$backend/.venv/bin/python"}
if ! test -x "$python_bin" && ! command -v "$python_bin" >/dev/null; then python_bin=python3; fi
qa=$(mktemp -d "${TMPDIR:-/tmp}/abh-synthetic-release.XXXXXXXX")
cleanup() { pg_ctl -D "$qa/data" -m immediate -w stop >/dev/null 2>&1 || true; }
trap cleanup EXIT
initdb -D "$qa/data" --auth=trust --no-instructions >"$qa/init.log" 2>&1
# No TCP listener; the private socket directory is accessible only to this OS user.
pg_ctl -D "$qa/data" -l "$qa/postgres.log" -o "-c listen_addresses= -k $qa -p 55449" -w start >/dev/null
psql -X -h "$qa" -p 55449 -d postgres -v ON_ERROR_STOP=1 -q -c 'CREATE ROLE portal_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS; CREATE ROLE portal_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;'
createdb -h "$qa" -p 55449 -O portal_owner student_portal_test
cd "$backend"
export PYTHONPATH="$backend${PYTHONPATH:+:$PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1
export PORTAL_TEST_OWNER_URL="postgresql+psycopg://portal_owner@/student_portal_test?host=$qa&port=55449"
export PORTAL_TEST_RUNTIME_URL="postgresql+psycopg://portal_app@/student_portal_test?host=$qa&port=55449"
export UPGRADE_EVIDENCE_DIRECTORY="$qa"
export PORTAL_MIGRATION_DATABASE_URL="$PORTAL_TEST_OWNER_URL" PORTAL_DATABASE_URL="$PORTAL_TEST_RUNTIME_URL"
# Exercise the deployed baseline upgrade with populated shared records before the full suite.
"$python_bin" -m alembic upgrade 0080_hod_department_workflows >"$qa/migrations.log" 2>&1 || { tail -85 "$qa/migrations.log"; exit 1; }
"$python_bin" - <<'PYBASELINE'
import hashlib, json, os, secrets
from sqlalchemy import create_engine, inspect, text
from scripts.seed_demo import seed
engine = create_engine(os.environ["PORTAL_TEST_OWNER_URL"], hide_parameters=True)
seed(engine, secrets.token_urlsafe(24), (("upgrade-fixture", "Synthetic upgrade fixture", ("Upgrade Learner",)),))
with engine.begin() as connection:
    records = {}
    for table in inspect(connection).get_table_names(schema="portal"):
        columns = [c["name"] for c in inspect(connection).get_columns(table, schema="portal")]
        rows = connection.execute(text('SELECT ' + ','.join('"'+c+'"' for c in columns) + ' FROM portal."'+table+'"')).all()
        records[table] = {"columns": columns, "digest": hashlib.sha256(json.dumps(sorted([list(r) for r in rows], key=str), default=str, sort_keys=True).encode()).hexdigest()}
with open(os.path.join(os.environ["UPGRADE_EVIDENCE_DIRECTORY"], "baseline.json"), "w") as output:
    json.dump(records, output)
engine.dispose()
PYBASELINE
"$python_bin" -m alembic upgrade head >>"$qa/migrations.log" 2>&1 || { tail -85 "$qa/migrations.log"; exit 1; }
"$python_bin" - <<'PYUPGRADE'
import hashlib, json, os
from sqlalchemy import create_engine, text
engine = create_engine(os.environ["PORTAL_TEST_OWNER_URL"], hide_parameters=True)
with open(os.path.join(os.environ["UPGRADE_EVIDENCE_DIRECTORY"], "baseline.json")) as source:
    records = json.load(source)
with engine.begin() as connection:
    for table, entry in records.items():
        rows = connection.execute(text('SELECT ' + ','.join('"'+c+'"' for c in entry["columns"]) + ' FROM portal."'+table+'"')).all()
        digest = hashlib.sha256(json.dumps(sorted([list(r) for r in rows], key=str), default=str, sort_keys=True).encode()).hexdigest()
        assert digest == entry["digest"], "Upgrade changed existing records in " + table
print(f"Upgrade verified: {len(records)} existing tables preserved from 0080 to head")
engine.dispose()
PYUPGRADE
"$python_bin" -m alembic current
"$python_bin" -m scripts.check_migration_head --test-environment
"$python_bin" -m pytest -q -p no:cacheprovider "$@"
pg_dump -h "$qa" -p 55449 -Fc -d student_portal_test -f "$qa/synthetic.dump"
createdb -h "$qa" -p 55449 -O portal_owner student_portal_restore
pg_restore -h "$qa" -p 55449 --exit-on-error -d student_portal_restore "$qa/synthetic.dump"
for table in students staff_profiles staff_audit_events academic_alert_policy program_departments academic_sections academic_section_students fee_email_deliveries admission_calendar_sync legacy_decision_audit academic_calendar_events student_oidc_links attendance_requests campus_activities campus_participations campus_participation_history mentor_slots mentor_bookings scholarship_schemes scholarship_applications alumni_profiles alumni_posts registration_windows registration_options registration_requests withdrawn_enrollments student_term_enrollments; do
  query="select count(*) from portal.$table"
  before=$(psql -XAt -h "$qa" -p 55449 -d student_portal_test -v ON_ERROR_STOP=1 -c "$query")
  after=$(psql -XAt -h "$qa" -p 55449 -d student_portal_restore -v ON_ERROR_STOP=1 -c "$query")
  test "$before" = "$after"
  echo "Restore verified: $table ($after rows)"
done
before=$(psql -XAt -h "$qa" -p 55449 -d student_portal_test -c 'select version_num from alembic_version')
after=$(psql -XAt -h "$qa" -p 55449 -d student_portal_restore -c 'select version_num from alembic_version')
test "$before" = "$after"
echo "Restore migration verified: $after"
echo "Synthetic checks passed. Private evidence: $qa"
