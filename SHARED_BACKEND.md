# Student UI and shared backend integration

The Next.js Student UI remains at the repository root. The verified FastAPI Student and Staff backend is under `backend/`, including the authoritative PostgreSQL schema and Alembic migrations. The integration commit preserves both Git histories.

## Local synthetic verification

1. Start FastAPI from `backend/` against a disposable PostgreSQL database using the backend README and synthetic accounts.
2. Set `DATA_SOURCE=shared` and `PORTAL_BACKEND_URL` in the root Next.js environment to the running FastAPI base URL, for example `http://127.0.0.1:8014` for isolated QA. The URL is server-only. Use HTTPS outside loopback and set `APP_URL` to the HTTPS frontend URL so the frontend sets secure cookies.
3. Run `npm ci` and `npm run dev` from the root. Open `/shared-student` and sign in with a synthetic Student account. The dashboard, academic and operational screens read from the same PostgreSQL records used by the FastAPI Staff Portal.
4. Open `/demo/staff` on the FastAPI base URL for the Staff workflows. Backend sign-in, role checks, and institution scoping remain authoritative.

## Shared mode coverage

The shared mode routes common Student URLs to the connected dashboard, courses and lessons, assignments, timed quizzes, attendance, timetable, exams, results and revaluation, fees, hostel and transport, leave, support, notifications, notices, documents and profile screens. It also supports assignment upload, offline transfer proof, lesson completion, leave submission, support replies and closure, document requests, notification read state, and profile edits. Authorized files are streamed through a fixed list of backend routes.

The team’s sample and Supabase modes remain available as separate modes. Shared mode has no fallback to either data store. Legacy screens with no shared backend mapping include alumni, placement, library, generic chat, scholarships, standalone course registration, and other campus tools. Shared mode does not yet provide password recovery, online checkout, optional attachments for all forms, full feature parity with every legacy screen, or production cutover.

Synthetic browser verification opened all 16 connected menus and exercised a quiz attempt, assignment PDF, offline proof upload, leave request, support question and reply, document request, notification read state, profile save, hall ticket, fee receipt, and transcript. A second tenant did not receive the first tenant’s assignments. Unexercised flows, such as lesson completion and revaluation submission on the new screens, still need browser acceptance.

Keep live database setup separate from Git. An authorized operator enters database connection details and signing keys in the backend deployment secret manager or a local ignored environment file. The Next.js server needs only the backend base URL. Do not copy secrets, real database rows, or backups into the checkout.
