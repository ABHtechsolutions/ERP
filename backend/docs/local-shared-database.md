# Local portals with shared hosted PostgreSQL

No Vercel deployment is needed for this workflow. Each trusted developer runs FastAPI locally and connects that backend to the same dedicated Supabase testing database. The local Student UI sends requests to its local FastAPI server. Staff uses that same API and database. Database credentials remain server-side.

Use Python 3.12 or newer and install `backend` dependencies in a virtual environment. Obtain the private runtime-only backend environment file through a secure handover. It contains PORTAL_DATABASE_URL and a stable PORTAL_JWT_SECRET; it must never be committed. Do not share migration-owner credentials with testers.

From backend, run:

```sh
python -m scripts.run_shared_backend --env-file /private/path/backend-runtime.env
```

Check `http://127.0.0.1:8000/health` and `/docs`. Staff sign-in is served at `/demo/staff`; serving this UI does not enable demo authentication or sandbox payments. The process binds only to localhost. Stop it with Ctrl+C. It does not seed, migrate, start or change a local PostgreSQL database.

The Next.js server-side API connection uses `PORTAL_BACKEND_URL=http://127.0.0.1:8000` in its private `.env.local`. Restart Next.js after changing configuration. Set `DATA_SOURCE=fastapi`, `PORTAL_INSTITUTION`, and `APP_URL` for the original UI. See [original UI connection and remaining gaps](original-student-ui-connection.md). Setting the backend URL alone does not establish that every screen is connected; `/shared-student` is a separate optional UI.

Each tester must use their own Student and Staff logins. Successful writes commit to the shared hosted database and are available to authorized users on the next fetch or refresh. Automatic browser updates without refresh require a separate subscription/polling feature.
