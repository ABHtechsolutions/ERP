"""Read-only migration head verification for the project's SQL-written migrations."""
import argparse
import os
from pathlib import Path
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine,text
from sqlalchemy.pool import NullPool


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file',type=Path)
    parser.add_argument('--url-key',choices=['PORTAL_DATABASE_URL','PORTAL_MIGRATION_DATABASE_URL'],default='PORTAL_DATABASE_URL')
    parser.add_argument('--test-environment',action='store_true',help='Use only the disposable student_portal_test owner environment')
    args=parser.parse_args()
    if args.test_environment:
        from sqlalchemy.engine import make_url
        url=os.environ.get('PORTAL_TEST_OWNER_URL','')
        if not url or make_url(url).database!='student_portal_test':raise SystemExit('Use only the disposable student_portal_test environment.')
    else:
        from dotenv import dotenv_values
        if not args.env_file or not args.env_file.expanduser().is_file():raise SystemExit('Pass the path to a private configuration file; do not pass a connection URL on the command line.')
        path=args.env_file.expanduser()
        if os.name=='posix' and path.stat().st_mode & 0o077:raise SystemExit('Restrict the private file to your OS user (chmod 600).')
        url=dotenv_values(path).get(args.url_key)
        if not url:raise SystemExit('The selected private connection key is missing.')
    expected=set(ScriptDirectory.from_config(Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))).get_heads())
    engine=None
    try:
        engine=create_engine(url,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':10})
        with engine.begin() as c:
            c.execute(text('SET TRANSACTION READ ONLY'))
            actual=set(MigrationContext.configure(c).get_current_heads())
    except Exception:
        raise SystemExit('NOT VERIFIED: database connectivity or migration-metadata read permission failed. Use an authorized private owner configuration for this read-only check. No schema was changed.') from None
    finally:
        if engine is not None:engine.dispose()
    print('Code head: '+', '.join(sorted(expected)))
    print('Database head: '+(', '.join(sorted(actual)) or 'none'))
    if actual!=expected:raise SystemExit('FAIL: database and code heads differ. Back up and verify the intended target before any upgrade; do not migrate the original database.')
    print('PASS: migration heads match (read-only).')


if __name__=='__main__':main()
