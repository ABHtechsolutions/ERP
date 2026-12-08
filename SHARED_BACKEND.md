# Student UI and shared backend integration

The Next.js Student UI remains at the repository root. The verified FastAPI Student and Staff backend is under `backend/`, including the authoritative PostgreSQL schema and Alembic migrations. The integration commit preserves both Git histories.

## Local synthetic verification

1. Start FastAPI from `backend/` against a disposable PostgreSQL database using the backend README and synthetic accounts.
2. Set `PORTAL_BACKEND_URL` in the root Next.js environment to the running FastAPI base URL, for example `http://127.0.0.1:8014` for isolated QA. The URL is server-only. Use HTTPS outside loopback and set `APP_URL` to the HTTPS frontend URL so the frontend sets secure cookies.
3. Run `npm ci` and `npm run dev` from the root. Open `/shared-student` and sign in with a synthetic Student account. The assignments, scores, and feedback come from the same PostgreSQL records used by the FastAPI Staff Portal.
4. Open `/demo/staff` on the FastAPI base URL for the Staff workflows. Backend sign-in, role checks, and institution scoping remain authoritative.

The shared Student page is a read-only assignment pilot with its own backend session. The original Student pages still use their existing sample/Supabase adapters. Connecting their other reads, writes, uploads, and recovery flows requires explicit API mapping and role-scope tests before cutover. Keep any live database migration separate from the Git merge. The branch contains schema migrations, not database rows, secrets, or backups.
