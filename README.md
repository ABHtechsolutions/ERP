# Student Portal (front end)

Next.js 16, TypeScript and Tailwind CSS web app for students.

The database and backend have been removed from this repository. The app
talks to a separate FastAPI backend over HTTP and holds no data of its own.
Without a running backend, nobody can sign in.

## Run it

```bash
npm install
cp .env.example .env.local   # then edit the values
npm run dev
```

Set these in `.env.local` (or in Vercel → Settings → Environment Variables):

| Name | Value |
| --- | --- |
| `DATA_SOURCE` | `fastapi` |
| `PORTAL_BACKEND_URL` | Address of the FastAPI backend, for example `http://127.0.0.1:8000` |
| `PORTAL_INSTITUTION` | The college slug the backend knows |
| `APP_URL` | The address of this site |

Never commit `.env.local`.

## Checks

```bash
npm run typecheck
npm test
npm run build
```

`/api/portal/status` shows whether the site can reach the backend. It
contains no secrets.
