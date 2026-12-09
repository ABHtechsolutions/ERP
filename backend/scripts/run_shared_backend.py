"""Run local FastAPI against an explicitly supplied shared test database configuration."""
import argparse
import os
from pathlib import Path
import uvicorn
from dotenv import dotenv_values
from app.main import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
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
    print(f'Local API: http://127.0.0.1:{args.port}; health: /health; documentation: /docs')
    uvicorn.run(app, host='127.0.0.1', port=args.port, proxy_headers=False, access_log=False)


if __name__ == '__main__':
    main()
