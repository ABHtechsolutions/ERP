# Original Student UI → local FastAPI → shared Supabase

## Connection and configuration

The original Next.js route tree runs with `DATA_SOURCE=fastapi`. Its original login form authenticates College ID and password against FastAPI; the institution comes from server configuration. FastAPI is the sole authentication, permission and database boundary. The original layout, styles and reusable UI components remain in use. Screens with different backend data contracts use those components to display the backend's actual fields; missing metadata is labeled rather than invented. The separate `/shared-student` UI remains optional and is not used for original-UI acceptance.

Set these non-secret values in `.env.local`:

```dotenv
DATA_SOURCE=fastapi
PORTAL_BACKEND_URL=http://127.0.0.1:8028
PORTAL_INSTITUTION=abh-tester-pilot
APP_URL=http://127.0.0.1:3028
```

The backend environment file must be obtained privately and contain only the restricted runtime database URL and stable JWT secret. On the current Mac it is stored in `~/.config/abh-portal/shared-supabase/backend-runtime.env`, mode 0600, outside Git. Do not share the database-owner configuration. No Supabase publishable or service-role key is needed by this SQL-through-FastAPI connection. The browser receives neither the SQL URL nor the JWT signing secret.

Start the backend from `backend` using an installed Python 3.12+ virtual environment:

```sh
python -m scripts.run_shared_backend --env-file "$HOME/.config/abh-portal/shared-supabase/backend-runtime.env" --port 8028
```

From the repository root, install frontend dependencies, then run:

```sh
npm ci
npm run dev -- --port 3028
```

Use `http://127.0.0.1:3028/login` for Students and `http://127.0.0.1:8028/demo/staff` for Staff. Both processes must remain running. These are localhost addresses, usable on the machine running the services. A manager running the checkout on another computer needs their own private backend configuration and local processes. Four remote browsers do not gain access to this Mac merely by pulling GitHub.

## Data and security behavior

- Successful writes commit to the same hosted PostgreSQL database; subsequent fetches and refreshes read those records. Automatic live updates in an already-open browser without refresh are not implemented by this connection.
- Student sessions use HTTP-only, SameSite=Lax cookies, secure on HTTPS. Expired access cookies can rotate a valid refresh token. Backend logout and password changes revoke server-side sessions. Authorization is checked by FastAPI, not by the presence of a cookie alone.
- Legacy sample/Supabase Writer access is blocked in FastAPI mode, including unsupported actions and old file/payment API routes. Backend failures do not become sample successes.
- The download proxy accepts only explicitly allowed Student resource paths and authenticates each backend request.
- Amounts from the shared ledger are in paise and are converted to rupees for display. Timetable sessions retain their actual dates rather than recur weekly. Attendance and GPA use published backend values rather than inferred grading rules.
- Hosted runtime connections are capped at three per backend process with no overflow. The previous unbounded connection-per-request configuration exhausted Supabase’s verified 15-client session pool during four simultaneous browser sessions. Database error parameters are hidden.
- No original Mac database is used, migrated, seeded or altered by this setup. No Docker or public deployment was introduced.

## Connected entry points

Original login and logout; dashboard and Academics navigation; courses and lesson content/completion/material downloads; assignments, PDF submission, published marks and feedback; timetable; attendance; published exam results, marksheets and transcripts; quizzes; examination and hall-ticket listing; fees, payment history and receipts; announcements and attachments; profile and emergency phone; notification preferences and password changes; leave requests; documents and certificate requests; support intake and history; hostel/transport allocations; library catalogue/availability/loans/reservations; placements/profile/offers; alumni clearance/mentor requests; Student–Staff chat; notifications.

“Connected” means an API adapter exists. It does not certify every workflow's manual acceptance. The browser evidence below and automated tests define what has actually been verified. Empty synthetic catalogues are not proof that every action in those catalogues works.

## Remaining gaps

| Area | Exact limitation |
|---|---|
| Academic calendar | Connected to shared academic dates/holidays with program/semester scope, independent publication/cancellation, retained history and notification deep links (0088). |
| Student registration | Original elective selection and course-change requests lack matching shared Student endpoints. |
| Discussions | Original discussion-board screens lack a shared Student discussion endpoint. Assigned chat is connected. |
| Events/clubs | Original events, clubs, memberships and participation certificates lack matching shared workflows. |
| Scholarships | Original scholarship applications lack matching shared workflows. |
| Mentor meetings | Original appointment slots and booking workflow lack matching shared endpoints. |
| Survey UI | Course, instructor and custom-template feedback are connected and verified through the original UI; existing aggregate privacy thresholds retained. |
| Dashboard previews | Some legacy previews remain unavailable; the dashboard explicitly identifies this. Dedicated connected screens may contain records absent from a preview. |
| Support | Creation, history, Student reply, resolution confirmation and feedback are connected and verified. Routing/SLA policies and optional attachments remain separate acceptance items. |
| Logistics | Shared allocations and charges connected; original outpass, mess-menu and complaint screens have no matching adapters. |
| Profile | Department/section/batch/DOB/blood group/ID expiry and emergency-contact name/relation are not exposed by the shared profile API; no values are manufactured. |
| Assignment receipts | Student API does not expose submitted-file size/download or grading timestamp. Receipt and grade remain visible. Ambiguous course-code/offering matches fail closed. |
| Account recovery | Manual administrator recovery; external email delivery is not enabled by this local connection. |
| Payments | Offline Finance processing; no simulated online success is exposed as a real payment. |
| External access | No hosted backend or public website is deployed. Localhost links work only where the services run. |

Unsupported screens show explicit capability messages. The complete portal must not be called finished while these gaps remain.

## Verification checkpoint

- Alembic head: `0080_hod_department_workflows`.
- 64 frontend tests passed, type checking passed and production build passed.
- 39 complete synthetic backend integration tests passed on a fresh isolated database; migration and restore checks passed.
- Earlier hosted API acceptance: 58 checks, including all four account pairs, Professor publication, four Student PDF submissions, four 9/10 grades/feedback and application-restart persistence.
- 34 final browser checks passed: all eight valid logins, all 13 Staff role dashboards, four Student profile writes/reloads, four exact 9/10 grades with feedback, Staff invalid-password rejection, and four saved profiles after an actual backend restart. The final run used four isolated browser contexts concurrently. Earlier browser/API runs verified invalid credentials for every account.
- A read-only transaction against the actual hosted database verified all four UI-written profile markers and four persisted Professor grades. The API and database migration head agree.
- 23 additional browser checks passed: 18 connected original routes, authenticated transcript PDF download, refresh-token recovery, a Professor message saved through the Staff UI and displayed in the original Student UI, and a Student reply saved and displayed to the Professor. These checks ran in two phases.
- Sanitized evidence is in [the evidence directory](evidence/original-ui-2026-12-10/). Credentials and transport headers are excluded.
- New adapter/download files pass targeted lint. No actual private runtime or tester secrets were found in tracked or new repository files.

## Additional original UI connections (2026-12-10)

Assignment detail now uses existing UI components for comments, saved drafts, assignment-specific PDF/DOCX/ZIP policies, resubmission history and protected stored-file downloads. Published course offering IDs prevent ambiguous cross-term code matching. Grades are displayed only in the Graded state. Fee reminders have a Student opt-in/withdrawal control, separate from institution enablement. Timetables now expose dated institution-timezone day/week/calendar-month views, class details and protected ICS/CSV export; academic holidays are now covered by the separately verified 0088 increment. No CSS or design system was replaced.

A Staff UI cache bug was corrected with file-digest asset URLs. Staff saves and navigation cannot overlap and overwrite another panel; role scope is still independently enforced by the backend.

Bank-transfer PDF proofs now go through the existing shared ledger with stable retry IDs. Finance verification remains required before changing balances; the original Student UI exposes the settled receipt and fee-structure PDF. See the completion evidence directory for the cross-portal browser and direct database checks.

## Concurrent login reliability (2026-12-15)

The shared layout and home page now await one request-local bootstrap before parallel navigation reads. Notifications are bundled through their existing scoped inbox service. This removes the request burst that caused CSE004's dashboard to time out during a four-user browser test. The same test then passed 19 checks for all eight updated tester logins, 13 roles per Staff account, and persisted assignment marks/feedback. Full validation: 46 backend tests, 101 frontend tests, build, lint, populated upgrade and fresh restore. See `evidence/login-reliability-2026-12-15`; no credentials or new production readiness claim are included.
