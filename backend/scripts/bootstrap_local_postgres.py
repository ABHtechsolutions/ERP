"""Provision the demo database on the default local Postgres.app server."""

import getpass
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


def main() -> None:
    psql = shutil.which("psql")
    if psql is None:
        psql = "/Applications/Postgres.app/Contents/Versions/latest/bin/psql"
        if not os.access(psql, os.X_OK):
            raise SystemExit("Install the PostgreSQL client tools or add psql to PATH.")

    env = {**os.environ, "PGCONNECT_TIMEOUT": "3"}
    base = [psql, "-X", "-v", "ON_ERROR_STOP=1", "-p", "5432"]
    admin = [*base, "-h", "/tmp", "-U", getpass.getuser(), "-d", "postgres"]
    if subprocess.run([*admin, "-q", "-c", "SELECT 1"], env=env, stdout=subprocess.DEVNULL).returncode:
        raise SystemExit("Run this command in your Mac Terminal with Postgres.app running on port 5432 and your macOS user authorized as a PostgreSQL administrator.")

    pending = Path(".demo/postgres.env")
    if not pending.exists():
        with NamedTemporaryFile(mode="w", dir=pending.parent) as config:
            config.write(
                f"PORTAL_DATABASE_URL=postgresql+psycopg://portal_app:{secrets.token_hex(24)}@127.0.0.1:5432/student_portal\n"
                f"PORTAL_MIGRATION_DATABASE_URL=postgresql+psycopg://portal_owner:{secrets.token_hex(24)}@127.0.0.1:5432/student_portal\n"
                f"PORTAL_JWT_SECRET={secrets.token_urlsafe(48)}\n"
            )
            config.flush()
            os.link(config.name, pending)

    config = dict(line.split("=", 1) for line in pending.read_text().splitlines())
    owner = urlsplit(config["PORTAL_MIGRATION_DATABASE_URL"])
    runtime = urlsplit(config["PORTAL_DATABASE_URL"])
    env.update(PORTAL_LOCAL_OWNER_PASSWORD=owner.password, PORTAL_LOCAL_APP_PASSWORD=runtime.password)
    result = subprocess.run([*admin, "-q"], env=env, text=True, input=r"""
SELECT pg_advisory_lock(271208503) AS bootstrap_lock \gset
SELECT NOT EXISTS (
    SELECT 1 FROM pg_database
    WHERE datname = 'student_portal' AND pg_get_userbyid(datdba) <> 'portal_owner'
) AS valid_owner \gset
\if :valid_owner
\getenv owner_password PORTAL_LOCAL_OWNER_PASSWORD
\getenv app_password PORTAL_LOCAL_APP_PASSWORD
BEGIN;
SELECT format(
    'CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L',
    role_name, password
)
FROM (VALUES ('portal_owner', :'owner_password'), ('portal_app', :'app_password')) AS desired(role_name, password)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = desired.role_name)
\gexec
COMMIT;
SELECT 'CREATE DATABASE student_portal OWNER portal_owner'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'student_portal')
\gexec
\else
\echo The existing student_portal database has a different owner. Configure its connection URLs in .env.
\endif
""")
    if result.returncode:
        raise SystemExit("PostgreSQL setup failed. Review the database error above before retrying.")

    for url in (owner, runtime):
        connection = [*base, "-h", "127.0.0.1", "-U", url.username, "-d", "student_portal"]
        check = """
            SELECT pg_get_userbyid(datdba) = 'portal_owner'
                   AND NOT rolsuper AND NOT rolbypassrls AND rolcanlogin
            FROM pg_database, pg_roles
            WHERE datname = current_database() AND rolname = current_user
        """
        result = subprocess.run(
            [*connection, "-w", "-At", "-c", check],
            env={**env, "PGPASSWORD": url.password},
            capture_output=True, text=True,
        )
        if result.returncode or result.stdout.strip() != "t":
            if result.stderr:
                print(result.stderr.strip(), file=sys.stderr)
            raise SystemExit(f"Could not validate PostgreSQL role {url.username}. For an existing setup, configure .env using the README.")

    os.link(pending, ".env")
    pending.unlink()
    print("Local PostgreSQL is configured for the Student Portal.")


if __name__ == "__main__":
    main()
