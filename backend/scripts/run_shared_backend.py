"""Run local FastAPI against an explicitly supplied shared test database configuration."""
import argparse
import os
from urllib.parse import urlsplit
from fastapi.responses import RedirectResponse
from pathlib import Path
import uvicorn
from dotenv import dotenv_values
from app.main import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--student-url', default='http://127.0.0.1:3028/login', help='Local Student UI login address')
    args = parser.parse_args()
    student = urlsplit(args.student_url)
    if student.scheme != 'http' or student.hostname not in ('127.0.0.1', 'localhost', '::1') or student.username or student.password or student.query or student.fragment or student.path != '/login':
        raise SystemExit('Student URL must be a local HTTP login address without credentials.')
    if not 1024 <= args.port <= 65535:
        raise SystemExit('Choose a localhost port from 1024 to 65535.')
    path = args.env_file.expanduser().resolve()
    if not path.is_file():
        raise SystemExit('The private backend configuration file was not found.')
    if os.name == 'posix' and path.stat().st_mode & 0o077:
        raise SystemExit('Restrict the private configuration file to your own user (chmod 600).')
    values = dotenv_values(path)
    if not values.get('PORTAL_DATABASE_URL') or not values.get('PORTAL_JWT_SECRET'):
        raise SystemExit('The private configuration needs PORTAL_DATABASE_URL and PORTAL_JWT_SECRET.')
    if values.get('PORTAL_MIGRATION_DATABASE_URL'):
        raise SystemExit('Use a runtime-only configuration without the database owner connection.')
    # Prevent unrelated machine environment variables from enabling special walkthrough profiles.
    for key in ('PORTAL_LIMITED_STAFF_LAUNCH','PORTAL_LOCAL_STAFF_WALKTHROUGH','PORTAL_DEMO_ENABLED'):
        os.environ[key] = '0'
    app = create_app(values['PORTAL_DATABASE_URL'], values['PORTAL_JWT_SECRET'], demo_enabled=False, staff_ui_enabled=True)
    @app.get('/', include_in_schema=False)
    @app.get('/login', include_in_schema=False)
    def student_entry():
        return RedirectResponse(args.student_url, status_code=307)

    print(f'Student sign-in: {args.student_url}\nStaff sign-in: http://127.0.0.1:{args.port}/demo/staff\nBackend health check: http://127.0.0.1:{args.port}/health', flush=True)
    uvicorn.run(app, host='127.0.0.1', port=args.port, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
