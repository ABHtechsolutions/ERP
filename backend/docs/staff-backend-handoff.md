# Staff backend handoff

The frontend developer can run FastAPI against their own native PostgreSQL database. The repository contains the database schema as Alembic migrations. Share the branch or reviewed commit and the schema history. The Mac staging database, exports, credentials and signing keys are local artifacts.

## Development setup

1. Check out `feature/staff-portal` from the approved Git repository. Install dependencies with `python -m pip install -e '.[test]'` inside a Python 3.12 virtual environment.
2. For a fresh synthetic integration database, create `staff_backend_dev` owned by `portal_owner`. Create a separate `portal_app` login. Both database roles should have neither superuser nor RLS bypass. For an existing team database, have its owner verify the current migration revision and backup before applying migrations. The Mac original and staging databases are separate environments.
3. Set `PORTAL_MIGRATION_DATABASE_URL` to the owner connection, `PORTAL_DATABASE_URL` to the runtime connection, and `PORTAL_JWT_SECRET` to a generated secret of at least 32 bytes. Use `PORTAL_ENV=development`. Leave `PORTAL_LIMITED_STAFF_LAUNCH` and `PORTAL_DEMO_ENABLED` unset for password-only API integration. Fresh synthetic Staff accounts can sign in without an authenticator. Accounts already enrolled in MFA continue to require their factor. The launch profile with enforced MFA is a separate deployment setting.
4. Run `python -m alembic upgrade head` on the approved development database. For a fresh synthetic database named `staff_backend_dev`, run `(umask 077; python -m scripts.seed_staff_integration > /private/path/synthetic-accounts.json)`. The seed provides two institutions, a multi-role Staff account and an independent approver in each. Add course, department and mentee allocations for screens that require scoped records.
5. Start `python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000`. Open `/docs` or consume `/openapi.json` for route definitions. Configure the frontend development server to proxy `/api` to FastAPI so requests stay same-origin.

## Staff API session flow

- POST `/api/v1/staff/auth/login` with `institution`, `identifier`, and `password`.
- Use the returned access token as a Bearer token. GET `/api/v1/staff/workspace` for available roles.
- PUT `/api/v1/staff/workspace/role` with `binding_id`. Replace the previous access token with the returned one before loading the dashboard or role routes. Role switches invalidate the prior access token.
- POST `/api/v1/staff/auth/refresh` with `refresh_token`. Replace both tokens after refresh.
- POST `/api/v1/staff/auth/logout` with the current Bearer token. Keep access tokens, refresh tokens and credentials out of logs and the repository.

The backend enforces tenant scope and active-role permissions. The frontend can use workspace roles to decide which actions to display.

## Mac walkthrough

For the synthetic staging database already provisioned on the Mac, the API can serve the password-only walkthrough on port 8012. Set `PORTAL_LOCAL_STAFF_WALKTHROUGH=1` with `PORTAL_ENV=local-staging`, demo and limited-launch modes off, and the verified private staging socket. Bind to localhost with `--no-proxy-headers`; this mode is for local viewing only and must not be served through a proxy. The synthetic `launch-role-demo` account has all 13 roles. It can browse each role in turn. Independent approval still needs a second authorized account. Existing MFA enrollments retain their factors; authenticator setup is hidden and unavailable in walkthrough mode.

### Change a Staff password

Authenticated Staff may use `PUT /api/v1/staff/auth/password` with `current_password` and `password`. The workspace also offers **Change password**. The new password must have at least 12 characters. A successful change revokes existing sessions, so the frontend should clear local tokens and require sign-in again.
