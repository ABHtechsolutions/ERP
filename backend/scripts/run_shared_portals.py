"""One-command local testing against the explicitly designated shared Supabase project."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.request import urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=Path.home()/'.config/abh-portal/shared-supabase/backend-runtime.env')
    parser.add_argument('--backend-port', type=int, default=8028)
    parser.add_argument('--frontend-port', type=int, default=3028)
    parser.add_argument('--production', action='store_true', help='Use the existing npm run build output instead of the development server')
    parser.add_argument('--check', action='store_true', help='Check configuration and the shared database without starting servers')
    args = parser.parse_args()
    if any(not 1024 <= port <= 65535 for port in (args.backend_port,args.frontend_port)) or args.backend_port==args.frontend_port:
        raise SystemExit('Choose two different localhost ports between 1024 and 65535.')
    path=args.env_file.expanduser().resolve()
    if not path.is_file():raise SystemExit('Private backend-runtime.env is missing. Save the privately supplied file at '+str(path)+' or pass --env-file with its location. Do not paste its contents into chat.')
    if os.name=='posix' and path.stat().st_mode & 0o077:
        raise SystemExit('Restrict the private file to your user: chmod 600 "'+str(path)+'"')
    try:
        from dotenv import dotenv_values
        from sqlalchemy import text
        from app.core.database import make_engine
    except ImportError:
        raise SystemExit('Backend dependencies are missing. From the repository root run: '+sys.executable+' -m pip install -e ./backend') from None
    values=dotenv_values(path)
    if not values.get('PORTAL_DATABASE_URL') or len(values.get('PORTAL_JWT_SECRET','').encode())<32 or values.get('PORTAL_MIGRATION_DATABASE_URL'):
        raise SystemExit('Use the supplied runtime-only backend file with its unchanged database connection and signing secret, not an owner configuration.')
    engine=None
    try:
        engine=make_engine(values['PORTAL_DATABASE_URL'])
        if not engine.url.host or not engine.url.host.endswith('.pooler.supabase.com') or engine.url.username!='portal_app.alqrcludmrgflocqwnzm':
            raise ValueError('wrong shared test target')
        with engine.begin() as c:
            c.execute(text('SET TRANSACTION READ ONLY'))
            if not c.scalar(text("SELECT EXISTS(SELECT 1 FROM portal.institutions WHERE slug='abh-tester-pilot')")):raise ValueError("missing test institution")
            if not c.scalar(text('SELECT NOT rolsuper AND NOT rolbypassrls FROM pg_roles WHERE rolname=current_user')):raise ValueError('unsafe database role')
            if not c.scalar(text("SELECT to_regclass('portal.staff_role_bindings') IS NOT NULL")):raise ValueError("missing Staff schema")
    except Exception:
        raise SystemExit('Shared test database verification failed. Check internet access and use the supplied backend-runtime.env for ABH testing. Connection details are intentionally hidden.') from None
    finally:
        if engine is not None:engine.dispose()
    print('PASS: restricted shared Supabase connection and institution abh-tester-pilot.',flush=True)
    root=Path(__file__).resolve().parents[2]
    next_cli=root/'node_modules/next/dist/bin/next'
    node=shutil.which('node')
    if not node or not next_cli.is_file():raise SystemExit('Frontend dependencies are missing. Install Node 26.4+ and run npm ci in the repository root.')
    version=subprocess.check_output([node,'--version'],text=True).strip().lstrip('v').split('.')
    if tuple(map(int,version[:2]))<(26,4):raise SystemExit('Node.js 26.4 or later is required.')
    if args.check:
        print('PASS: local prerequisites. Ready to run npm run portal:shared.',flush=True);return
    for port in (args.backend_port,args.frontend_port):
        try:
            with socket.socket() as listener:listener.bind(('127.0.0.1',port))
        except OSError:raise SystemExit(f'Port {port} is already in use. Stop the previous portal in its terminal or choose different launcher ports. No existing process was stopped.') from None
    env=os.environ.copy()
    # Runtime DB credentials belong to FastAPI only, even if the parent shell exported them.
    for key in tuple(env):
        if key in ('PORTAL_DATABASE_URL','PORTAL_MIGRATION_DATABASE_URL','PORTAL_JWT_SECRET','SUPABASE_SECRET_KEY','SUPABASE_SERVICE_ROLE_KEY'):
            env.pop(key)
    env.update(DATA_SOURCE='fastapi',PORTAL_INSTITUTION='abh-tester-pilot',PORTAL_BACKEND_URL=f'http://127.0.0.1:{args.backend_port}',APP_URL=f'http://127.0.0.1:{args.frontend_port}')
    children=[]
    def stop(*unused):
        for child in children:
            if child.poll() is None:child.terminate()
        for child in children:
            try:child.wait(timeout=8)
            except subprocess.TimeoutExpired:child.kill();child.wait()
    def interrupted(*unused):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    try:
        children.append(subprocess.Popen([sys.executable,'-m','scripts.run_shared_backend','--env-file',str(path),'--port',str(args.backend_port),'--student-url',f'http://127.0.0.1:{args.frontend_port}/login'],cwd=root/'backend',env=env))
        healthy=False
        for _ in range(30):
            if children[0].poll() is not None:break
            try:
                with urlopen(f'http://127.0.0.1:{args.backend_port}/health',timeout=2) as response:
                    healthy=response.status==200
            except Exception:pass
            if healthy:break
            time.sleep(.5)
        if not healthy:raise SystemExit('The shared backend did not become healthy; the UI was not started. Check the backend message above.')
        children.append(subprocess.Popen([node,str(next_cli),'start' if args.production else 'dev','-H','127.0.0.1','--port',str(args.frontend_port)],cwd=root,env=env))
        print(f'Student: http://127.0.0.1:{args.frontend_port}/login\nStaff: http://127.0.0.1:{args.backend_port}/demo/staff\nInstitution: abh-tester-pilot\nKeep this terminal open. Ctrl+C stops only these two services.',flush=True)
        while all(child.poll() is None for child in children):time.sleep(.5)
        raise SystemExit('A portal process stopped. Both launcher-owned services have been stopped; check the messages above.')
    except KeyboardInterrupt:pass
    finally:stop()


if __name__=='__main__':main()
