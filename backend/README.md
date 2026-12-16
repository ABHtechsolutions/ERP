# ABH Student Portal backend

The first development slice runs in this Codex workspace. It provides institution-scoped login by email or roll number, JWT access, rotating refresh sessions, logout, and self-service student profile access. It uses PostgreSQL, FastAPI, SQLAlchemy Core and Alembic.

Run `scripts/start_demo.sh` and open [the localhost Student Portal](http://localhost:8000/demo). The [local shared database setup](docs/local-shared-database.md) and the [original Student UI connection](docs/original-student-ui-connection.md) cover startup and verification.

See the [requirements matrix](docs/staff-requirements-matrix.md), [completion checklist](docs/portal-completion-checklist.json), and [backend handoff](docs/staff-backend-handoff.md).

## Shared test database and isolated integration tests

For the existing hosted testing project, use `npm run portal:shared` from the
repository root with the privately supplied runtime file. Do not run the legacy
local demo setup below against the shared database or original Mac database.

For integration tests on Mac/Linux, install the declared backend test dependencies
and native PostgreSQL server/client tools (`initdb`, `pg_ctl`, `psql`, `createdb`,
`pg_dump`, `pg_restore`). The test runner discovers common Postgres.app/Homebrew
locations and creates its own private socket-only PostgreSQL cluster:

```sh
# From the repository root; uses backend/.venv when present.
npm run test:backend
```

Set `PYTHON` to another installed project virtual-environment interpreter if
needed. The runner creates `student_portal_test` as its isolated cluster admin,
uses separate restricted `portal_owner`/`portal_app` roles, configures test URLs,
verifies a populated 0080-to-head upgrade, runs the suite, restores the dump into
a second disposable database and stops only its own cluster. It never connects
to an existing local database. Do not grant CREATEDB or SUPERUSER to application
roles to make tests pass. `pythonpath = ["."]` allows direct pytest imports from
`backend`; integration execution still needs the disposable database environment.

### Read-only migration version check

Use a private configuration file with an authorized metadata-reading connection:

```sh
# From backend; this command performs no migration or writes.
.venv/bin/python -m scripts.check_migration_head --env-file /private/path/owner.env --url-key PORTAL_MIGRATION_DATABASE_URL
```

The restricted shared runtime role may lack permission to read Alembic metadata.
Do not widen its grants just to run the checker. Our migrations are explicit SQL,
without an ORM `target_metadata`; even at the correct head `alembic check` fails
because autogeneration metadata is absent. Use the read-only head comparison and
the populated migration/integration/restore checks, not a fake empty metadata
configuration that would hide schema drift.

Before upgrading any existing development database: verify its identity, make a
private pg_dump with a compatible client, restore and validate a separate copy,
then upgrade that approved copy with the private owner connection. Retain the
original. 0088 is forward-only; never attempt to downgrade away its history.
The original Mac database must remain untouched.

## Start locally

Requires Python 3.12 or newer and a native PostgreSQL server with `psql`. On macOS, start your local server in Postgres.app. The examples use port 5432. If your server uses a different port, use it in the commands and in both database URLs.

For a fresh Postgres.app server, run this from the project folder in Mac Terminal:

```sh
./scripts/start_demo.sh
```

The script connects to the local server on port 5432 as your macOS user, creates the project database and roles if needed, and writes `.env` after checking both connections. It then installs the Python dependencies, applies migrations, seeds the demo and checks the API. The first run needs internet access for missing Python packages. The script preserves passwords for existing database roles. Use manual setup if the project roles already have passwords or your server uses a custom port, socket path, or administrator.

### Manual database setup

Open a PostgreSQL session as your local database administrator. In Postgres.app, the local administrator is usually your macOS username.

```sh
psql -p 5432 -d postgres
```

Run these commands once for a fresh local setup. If the roles or database already exist, reuse their configuration.

```sql
CREATE ROLE portal_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE portal_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
\password portal_owner
\password portal_app
CREATE DATABASE student_portal OWNER portal_owner;
\q
```

Use distinct passwords for the two roles. URL-encode any special characters when adding them to the connection URLs, or generate URL-safe passwords with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`.

For a fresh setup, create the local environment file and generate a signing secret.

```sh
(umask 077; set -C; cat .env.example > .env)
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
```

Replace the password placeholders in `.env` with the passwords you configured and set `PORTAL_JWT_SECRET` to the generated value. If `.env` already exists, edit its database URLs to match your native server. Test both roles over TCP before running migrations.

```sh
psql -h 127.0.0.1 -p 5432 -U portal_owner -d student_portal -c 'SELECT current_user'
psql -h 127.0.0.1 -p 5432 -U portal_app -d student_portal -c 'SELECT current_user'
```

To launch the demo, run `scripts/start_demo.sh`. To run the API with the basic development seed, use the following commands.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
alembic upgrade head
python -m scripts.seed_students
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs). The seed command prints fictional institution slugs, roll numbers, emails and a temporary password. Send one of those identities to the login endpoint, then put its access token into Swagger’s **Authorize** field.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Check database connectivity and that the API role is subject to row-level security. |
| POST | `/api/v1/auth/login` | Accept `institution`, `identifier` and `password`. Identifier is the student’s email or roll number. |
| POST | `/api/v1/auth/refresh` | Exchange `refresh_token` for a new token pair. |
| POST | `/api/v1/auth/logout` | Revoke the current session. Requires a bearer access token. |
| GET | `/api/v1/me/profile` | Read the authenticated student’s institutional profile. |
| PATCH | `/api/v1/me/profile` | Change mobile, emergency contact or address. Omit fields to keep their values, or send null to clear them. |
| GET | `/api/v1/me/dashboard` | Student and course progress, attendance, today's timetable, upcoming assignments and unread notification count. |
| GET | `/api/v1/me/attendance`, `/api/v1/me/attendance/history` | Published attendance summary and paginated history. |
| GET | `/api/v1/me/timetable`, `/api/v1/me/timetable/export` | Classes by inclusive date range and CSV or iCalendar downloads. |
| GET, POST | `/api/v1/me/leave-requests` | List owned requests or submit dates, reason, a UUID `submission_key` and optional `proof` containing a PDF `filename` and base64 `data`. The PDF limit is 5 MiB. |
| GET, PUT | `/api/v1/me/notifications`, `/api/v1/me/notifications/{id}/read`, `/api/v1/me/notifications/read-all` | Read the student's inbox and mark notifications as read. |
| GET | `/api/v1/me/exams`, `/api/v1/me/results`, `/api/v1/me/results/{id}` | Published exam schedules, eligibility and term results. |
| GET | `/api/v1/me/exams/{exam_id}/hall-ticket` | Download an issued PDF for the signed-in student's eligible, published exam. |

Migration ownership and runtime access use distinct database roles. Student data has a tenant-scoped program foreign key. The signed session determines tenant and student context, which is applied locally to the transaction. PostgreSQL RLS restricts profile rows to the current student.

### Assessment demo

- Open **Assignments and quizzes** to filter assessments, save a draft with a file and optional comment, submit it, and read feedback. The sample assignment accepts PDF, DOCX and ZIP files up to 5 MB.
- Sign in to `demo-north` as `demo-reviewer` with the existing local demo password to download submissions, mark them under review, grade them, or request resubmission with a deadline. Reviewers are scoped to their allocated course offering. Demo seeding creates only fictional reviewer accounts.
- The sample quiz allows two ten-minute attempts. The server enforces the deadline and grades the submitted answers. Answer keys are never returned to students.

## Integration tests

Use a disposable database distinct from the seeded development database. Run `createdb` as your local PostgreSQL administrator. Substitute the same port and URL-encoded passwords as in `.env`. Run the Alembic and pytest commands inside the project's Python environment.

```sh
createdb -p 5432 -O portal_owner student_portal_test
export PORTAL_TEST_OWNER_URL='postgresql+psycopg://portal_owner:REPLACE_OWNER_PASSWORD@127.0.0.1:5432/student_portal_test'
export PORTAL_TEST_RUNTIME_URL='postgresql+psycopg://portal_app:REPLACE_APP_PASSWORD@127.0.0.1:5432/student_portal_test'
PORTAL_MIGRATION_DATABASE_URL="$PORTAL_TEST_OWNER_URL" alembic upgrade head
python -m pytest -q
```

Tests cover email and roll number sign-in, unauthorized requests, editable profile fields, refresh-token replay and logout, login throttling, row isolation between students and colleges, and database rejection of cross-institution program references. Test fixtures add synthetic records to the disposable database.

## Current scope

See [Staff data architecture](docs/staff-data-architecture.md) for the broader architecture and the [Supabase testing status](docs/supabase-testing-status.md) for verification, setup, and open decisions. The local portal includes conditional first-login setup, password recovery, profile preferences, course doubts, staff quiz authoring, assignment policies, leave decisions, attendance corrections, hall-ticket issuance, marksheets, transcripts and revaluation. It also includes sandbox fees and receipts, document review, certificate requests, support, announcements and the related dashboard widgets. Use the running server's `/docs` for the current API operations and schemas.

The local recovery flow writes a code to `.demo/recovery/<challenge-id>.txt` for fictional accounts. Configure `PORTAL_RECOVERY_SMTP_HOST` and `PORTAL_RECOVERY_FROM` for delivery outside the demo. The optional `PORTAL_RECOVERY_SMTP_PORT` defaults to 465. The server verifies the implicit TLS connection. Optional SMTP login uses `PORTAL_RECOVERY_SMTP_USER` and `PORTAL_RECOVERY_SMTP_PASSWORD`. For live payments, the selected institution provider requires a production integration and reconciliation configuration. Keep demo flags and seed data out of deployment.

## Staff Portal development

The shared application serves the Staff demo at `/demo/staff` when demo mode is enabled. Staff sessions have their own token audience and one selected role binding at a time. The Staff demo includes sign-in, workspace selection and initial scoped counts. Faculty offering, mentor student and academic department scopes require explicit allocations. Operational workflows are pending.

For the isolated demo, start a separate native PostgreSQL cluster with a private socket directory such as `/private/tmp/abh-staff-demo-local` and no TCP listener. Create `portal_owner` and `portal_app` roles without superuser or RLS bypass and create `staff_portal_demo` owned by `portal_owner`. Set the owner and runtime URLs to that database via the private socket. Set a distinct high-entropy `PORTAL_JWT_SECRET`, `PORTAL_ENV=development` and `PORTAL_DEMO_ENABLED=1`. Run `alembic upgrade head`, then `python -m scripts.seed_staff_demo`. Save the generated fictional credentials in a private local file. Run `uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8011` and open `/demo` or `/demo/staff` on that port.

The Staff demo includes course, result and institution notice approval requests. Use the separate approver credentials to review requests since the requester may not decide their own request. Staff inbox entries and management audit records are available under the selected role. The teaching APIs use allocated offerings. Mentors can track private follow-ups for assigned students. Support can handle tickets assigned to the signed-in operator, and Finance can review offline payment proofs. The demo seeds course offerings, a mentee and separate Staff and Management identities. The integration suite seeds additional academic, payment and support records.

Current coverage and remaining requirements are listed in [the Staff delivery status](docs/staff-delivery-status.md).


### Admissions, enrollment and Staff onboarding

In the Staff demo, select **Admissions** to create leads, record pipeline stages and review PDFs. Use the separate **Management** account for an independent selection decision. Generate an offer code and provide it with the application ID. The applicant enters both at `/demo/applicant`. Accepting the offer reserves an inactive Student account and creates an invoice in the existing fee ledger.

Use the **Finance** role to upload the admission transfer proof and verify it in Payment review. An admissions counselor can then enroll the applicant in the published offerings configured for the selected program and generate a Student activation code. The applicant uses the same Applicant page to activate their account and set a password. Offer and activation codes are delivered manually in the synthetic demo.

In **User Administration**, invite Staff with an operational role. The recipient uses the Applicant page to set a Staff password with their invitation ID and code. A user administrator must verify and activate the accepted account first. Role revocation and deactivation revoke Staff sessions. Management and user administration privileges require separate provisioning.


### Staff leave, payroll inputs, hostel, transport and timetable

Use the demo Employee account to request leave in **My leave**, then switch to the separate Staff account with the HR role to review it. HR can submit allowances, deductions, overtime and approved unpaid leave as payroll inputs. Use the separate Management account to review these inputs. Payroll input approval does not run payroll, calculate statutory balances or issue a payment.

The **Hostel and transport** workspace manages room and route inventory, ordered route stops, capacity and dated allocations. Start dates are inclusive and departure dates are exclusive. Paid allocations create invoices in the shared fee ledger, and students can see their assignments under **Fees and payments → Hostel and transport**. Releasing an allocation restores availability on the departure date and keeps the existing invoice and payment history. Fee adjustments and refunds are separate finance workflows.

The **Academic Coordination** role allocates faculty and creates or publishes timetable entries for authorized departments. Published updates appear in the Student timetable and inbox. Overlapping published classes and exam room conflicts are rejected. Attendance already published for a class prevents timetable edits to that record.


### Exam Cell and Finance

Select **Exam Cell** and open **Exams and hall tickets**. The workspace uses published offerings in the selected role's assigned departments. Create a draft or publish an exam, set eligibility in the roster, then issue the hall ticket for each eligible student. The Student Portal reads the same exam and ticket records. Rescheduling, cancellation and eligibility changes revoke stale tickets. Reissue generates a ticket with the current schedule; superseded ticket metadata and a digest are retained.

In **Finance**, issue an invoice, filter past-due invoices, and send a Student inbox reminder. Students can submit an offline bank transfer proof through the existing fee flow, and Finance can verify it in **Payment review**. The original receipt records the settled payment. The invoice summary includes credits, recorded refunds, net paid and outstanding amounts.

Finance can request a concession, discount, scholarship or offline refund. A different staff member in the Management workspace reviews the request. Approved credits apply to the invoice automatically. For refunds, Finance records the external transaction reference after the refund has taken place. A refund reduces net paid, so it can reopen an outstanding balance if the charge remains due. Reconciliation reports group payments and recorded refunds over the selected dates. The demo uses synthetic transactions.

### Curriculum, corrections, and Management queues

Use **Curriculum** to submit course content for review. Changes stay out of the Student view until a separate HOD or academic coordinator approves them. Catalog content is shared across offerings of a course, so authoring requires scope over every published offering affected by the change.

Use **Attendance corrections** as a HOD or academic coordinator to correct an already published mark, give a reason, and preserve its prior values. A stale correction must be reloaded. Use **Course discussions** as faculty or HOD to reply to a private student question, resolve it, or reopen it before the student closes it.

Management's **Operations queues** shows counts and pageable lists for pending approvals other staff submitted, admissions decisions, offline payments waiting for verification, and open support tickets.
