# Student portal

Student-side web app built with Next.js, TypeScript and Tailwind CSS. It reads and writes the real PostgreSQL database through the FastAPI backend in `backend/`. There is no built-in sample data and no public demo login.

## Requirements

- Node.js 26.4 or later and npm
- Python 3.12 or later and PostgreSQL (for the backend)
- Git

## Install

```sh
npm install
```

## Configure

```sh
cp .env.example .env.local
```

Set `PORTAL_BACKEND_URL` to the backend address (for example `http://127.0.0.1:8000` locally). On Vercel it is injected by the service binding in `vercel.json`. Never commit `.env.local`.

## Set up the database and backend

Follow `backend/README.md`: create the PostgreSQL roles, set `PORTAL_DATABASE_URL`, `PORTAL_MIGRATION_DATABASE_URL` and `PORTAL_JWT_SECRET`, then run `alembic upgrade head` and start the API. The database starts empty. Real students and staff must be loaded into it; accounts exist only for people you add.

## Start

```sh
npm run dev
```

Open http://localhost:3000 and sign in with an institution code and a real account.

## Stop

Press `Ctrl+C` in the terminal running the app. If the terminal is gone:

```sh
lsof -ti tcp:3000 | xargs kill
```

## Test and build

```sh
npm run lint
npm run typecheck
npm test            # business rules, payments and row-level security
npm run build
npm run smoke       # browser journeys and screen checks; run after build
npm start           # serve the production build on http://localhost:3000
```

- `npm test` checks row-level security with PGlite, an embedded Postgres. Supabase sign-in and storage are stubbed.
- `npm run smoke` starts its own server on port 3100 (set `SMOKE_PORT` to use another) with a temporary copy of the data, drives Chrome with a throwaway profile, then stops both. Your data is not touched.

## Faculty and admin actions

This app has no staff screens. Use these commands instead.

```sh
npm run staff -- pending                                   # list requests waiting for a decision
npm run staff -- review requests <id> approved             # table name and id come from "pending"
npm run staff -- verify-document <id> verified
npm run staff -- reply-ticket <id> "Reply text"
npm run staff -- grade SC23CS041 a-se1 18 "Feedback"
npm run staff -- cancel-class slot-1-0 2027-01-04 "Reason" # slot-<weekday 1-6>-<period 0-3>
npm run staff -- move-class slot-2-1 2027-01-05 D-201
npm run staff -- loans
npm run staff -- return-book <loanId>                      # bills the fine if overdue
npm run staff -- notice "Title" "Body"
```

Posting a class change needs a date that falls on that slot's weekday.

## Icons

The app draws its icons from `src/components/icons.tsx`: bold solid animated icons with cut-out details (plain SVG with CSS motion, no packages). Each plays once when its link or button is hovered, focused or becomes the current page, and not at all when the person has asked for reduced motion. The accent colour is `--ai-ac` in `src/app/globals.css`. Each icon has a `frame` entry in `icons.tsx` that centres and sizes it; if you add or redraw an icon, re-measure its bounding box and update that entry so it stays aligned.

The earlier glossy 3D icons are kept but not used right now: `public/icons/*.png` are original Blender renders and `scripts/render-icons.py` redraws them (Blender 4.2 or newer and macOS; `blender -b -P scripts/render-icons.py`, or `/Applications/Blender.app/Contents/MacOS/Blender` if `blender` is not on your PATH). To use them again, draw an `<Image src={`/icons/${name}.png`} />` inside `Glyph` in `icons.tsx` instead of the SVG.

## Payments

With no keys, a built-in simulated gateway is used. No money moves and no card details are asked for.

For Razorpay **test mode**, set `RAZORPAY_KEY_ID` (must start with `rzp_test_`) and `RAZORPAY_KEY_SECRET` in `.env.local` and restart. Live keys are rejected. The webhook at `/api/payments/webhook` needs `RAZORPAY_WEBHOOK_SECRET` and a public address, so it cannot be reached on localhost. The Razorpay path is tested only with a faked gateway.

## Project layout

```
src/app/            screens and routes
src/components/     shared interface parts
src/features/       forms, server actions, rules, payments
src/lib/            schema, sample data, data access, sign-in, calculations
supabase/migrations SQL (0001 is generated from src/lib/schema.ts)
scripts/            SQL generation, seeding, staff actions, browser test
tests/
```

After changing `src/lib/schema.ts`, run `npm run db:generate` and `npm run sample:reset`.

## Known limits

- Supabase mode and the real Razorpay gateway have not been tried.
- In Supabase mode, actions that write several rows are not wrapped in a database transaction, so a failure part-way can leave them half done.
- No email, SMS or push messages are sent. Notification settings are only saved.
- Videos, class links and e-resources point to placeholder `example.com` addresses.
- Hall tickets, certificates, receipts and transcripts are samples and say so.
- Bus position is worked out from the timetable, not GPS.
- Grievance and anti-ragging screens collect nothing until the college confirms its procedure. Campus emergency numbers are blank for the same reason.
- Uploads are checked for size and file type, not scanned for viruses.
- The sign-in attempt limit is held in memory and resets when the app restarts.
- The sample data file suits one person on one computer, not many users at once.
- Not tested with a screen reader, or in Safari or Firefox.
- TypeScript 6 and ESLint 9 are used because the Next.js lint tools do not yet support TypeScript 7 or ESLint 10.

## Common errors

| Message or problem | Fix |
|---|---|
| `cd: no such file or directory` | Keep the quotes: the folder name `ERP ` ends in a space. |
| `EADDRINUSE` or port 3000 in use | `lsof -ti tcp:3000 \| xargs kill`, then start again. |
| Another dev server is already running | Stop the other one with the command above. |
| `Missing SUPABASE_URL` (or similar) | Fill in `.env.local`, or set `DATA_SOURCE=sample`. |
| `relation "..." does not exist` or `permission denied` | Run both SQL files in the Supabase SQL Editor. |
| Font download fails | The first `dev` or `build` fetches Inter from Google Fonts. Connect to the internet and retry. |
| "Too many attempts" at sign-in | Wait 5 minutes or restart the app. |
| Forgot a changed sample password, or data looks wrong | `npm run sample:reset` |
| `npm run smoke`: Chrome did not start | `CHROME_PATH="/path/to/chrome" npm run smoke` |
| `npm run smoke`: pages missing or old | Run `npm run build` first. |
| `EBADENGINE` warning | Upgrade Node: `brew update && brew upgrade node` |
| Odd errors after updating packages | `rm -rf .next node_modules && npm install` |
