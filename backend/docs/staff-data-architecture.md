# Staff Portal data architecture

Status: proposal for review. The Desktop application is the candidate Student Portal baseline. Its source is outside Git. The named repository tracks only a README and ignore rules at 5fe8668. The local database reports revision 0023_student_workflows. A read-only archive restored into a private PostgreSQL cluster at the same revision. Catalog inspection on the restore found RLS enabled on 39 of 48 portal tables. Each remaining table needs classification by ownership and runtime grants before any isolation claim.

## Shared application

One FastAPI app serves Student and Staff routes and uses one PostgreSQL schema and Alembic history. Retain existing Student login, tokens, URLs, response shapes, record identifiers and publication rules. Build Staff screens as a separate entry within the existing frontend. Use one integrated localhost demo backed by an isolated database. Read-only dashboard projections call the same domain queries as operational modules. Preserve existing faculty assessment authoring, assignment reviews, attendance corrections, student leave, hall tickets, fees, documents, revaluation and notices; generalize their authorization and services where the current behavior is narrower than the PDF.

## Identity and permissions

Resolve the institution slug and staff identifier through a restricted login function, then verify credentials, active institutional membership and any tenant MFA policy. Reuse users, memberships, sessions and refresh rotation. Add verified staff identifier and profile linkage. An authenticated staff session chooses exactly one enabled binding. Store its binding ID server-side with a session authorization version. On switch or revocation, invalidate earlier role tokens and rebuild menu capabilities from the current binding. Check scope at every API call, service query, bulk item, export, download and queued action. Use transaction-local database settings derived from the verified session, clear them at transaction end, and fail closed when context is missing.

Application authorization checks role, action and object scope. RLS uses institutional ownership and, where applicable, active binding scope with write checks. Use composite institution foreign keys to prevent cross-tenant links, separate owner and runtime roles, review privileged database functions and test their execute grants and fixed search paths. Apply authorization before filters, aggregates and pagination. Keep mentor case notes and guardian contact fields in narrower permissions than the student summary. Administrative functions require explicit grants and cannot grant a scope the administrator is unauthorized to delegate.

| Role | Default scope | Examples of allowed work |
|---|---|---|
| Professor | Allocated course offerings and their enrollments | Content, attendance, assessments, course analytics and draft marks. Publication and leave decisions require explicit grants. |
| Assistant Professor | Allocated offerings and enrolled students | Prepare content, mark attendance, evaluate, and submit marks for review. |
| Mentor | Effective mentee assignments | Student 360 with approved fields, counseling, alerts, tasks and follow-ups. |
| HOD and authorized academic roles | Assigned departments, offerings or exam cohorts | Review marks and curriculum, approve permitted corrections or leave, or operate exam workflows. |
| Management | Assigned institution or narrower delegation | Institutional reporting and authorized approvals. Record visibility still follows module and action. |
| Admin Staff | Assigned operating function and data scope | Admissions, finance, exam cell, coordination, HR, support, or hostel/transport. Each function gets its own grant. |
| Authorized user administrator | Assigned institution or delegated scope | Invite, verify and deactivate staff, manage permissible role assignments and revoke sessions. |

## Proposed physical model and data dictionary

Names below are candidates. Match existing schema functions and policies before migration. All new IDs are UUID, event times are timestamptz, and institution ownership participates in foreign keys and uniqueness as applicable.

| Relation and keys | Important fields and relationships |
|---|---|
| Existing institutions, users, memberships, students, sessions | Membership anchors staff-to-tenant identity. Preserve institutional student profile as one record across CRM, LMS, support and finance. Add staff binding and authorization version to sessions additively. |
| staff_profiles (institution_id, user_id) | Membership FK, normalized employee ID unique per institution, department, designation, reporting manager and lifecycle state. Invitations store hashed one-use tokens and expiry. |
| staff_role_bindings (institution_id, id) | Staff FK, role code, validity range, revocation and version. Scope links reference departments, offerings, mentee assignments or operations through typed relationships. Tenant-wide scope is explicit. |
| faculty_allocations (institution_id, id) | Staff and course offering FKs, effective interval and assignment type. Review and migrate the existing assignment reviewer/author grants before consolidation. |
| mentor_assignments (institution_id, id), mentor_cases (institution_id, id) | Assignment connects eligible staff to a student or resolved cohort scope with effective dates. Case references assignment and student, tracks risk source, restricted notes, follow-up, due date and resolution. |
| approval requests and decisions (institution_id, id) | One pending request per domain record and version where required. Use typed link tables/domain keys for course, marks, results, leave, invoices and notices. Store submitter binding, required approver scope, outcome, reason, policy version and timestamps. |
| audit_events and outbox_events (institution_id, id) | Append-only audit uses actor, active binding, action, target, redacted change, source metadata and outcome. Outbox uses an idempotency key, audience, delivery state, attempts and scheduled time. Feed shared notifications and delivery reports. |
| admissions leads, applications and stage events (institution_id, id) | Counselor binding, intake/program, stage, communication and follow-up, document references, decision and offer. Enrollment links to the existing student and membership in one idempotent transition. |
| Existing learning, attendance and assessment relations | Reuse courses, offerings, enrollments, units, lessons, materials, sessions, attendance and corrections, assignments, submissions and quizzes. Add supported section delivery identity, attendance policy version and publication metadata without changing historical IDs. |
| Existing exam, finance, services and message relations | Reuse exam sessions, registrations, hall tickets, term results and results lines, invoices, payments, leave, revaluation, student documents, support, announcements and notifications. Add only missing draft, authorization, approval or reconciliation details. |
| HR and logistics operational records | Link onboarding and leave to staff profiles. Track payroll inputs as restricted records. Rooms, routes and allocations reference students and shared invoicing. Retain allocation history. |

For critical changes, validate the current state and version in the same transaction as the domain transition, approval decision, audit event and outbox record. Retry delivery separately with a unique event key. Keep published attendance, marks, results and transactions historically traceable through corrections or reversals. Keep raw credentials, payment secrets and uploaded document bytes out of audit records.

## Approval and implementation order

Review the PDF inconsistencies explicitly. Management authorizes institution result release, exam staff executes it, and professors may publish course feedback within their assigned scope. A mentor dashboard grants assigned student access. Any departmental CRM visibility needs an independent delegation. Local verification can use synthetic rules. The pilot team still owns institution-specific academic structure, official data ownership/import, attendance thresholds and correction windows, grading, approval chains, guardian access and channels, file retention/location, and provider choices. Confirm scope for placement, alumni and any provider integrations.

Establish a Git Student baseline by importing a vetted source allowlist to a review branch descending from 5fe8668 or by identifying a canonical code-bearing commit. Keep credentials, demo state, database dumps, logs and institution records outside Git. Verify the source manifest, a clean migration chain and a full disposable database regression run. Base feature/staff-portal on the accepted baseline. Add schema changes after 0023 only after comparing both branch heads. Test upgrade, data retention, runtime permissions and restore recovery on copies. Use a local integration branch and a dedicated localhost port after checking availability. Main merge requires separate approval after verification.

### Mentor background worker

Apply migration `0042_mentor_automation` to the target Staff environment. Provision a dedicated PostgreSQL login for the worker, grant `USAGE` on schema `portal`, and grant `EXECUTE` on `portal.refresh_mentor_risk_notices()`, `portal.next_guardian_message()` and `portal.finish_guardian_message(uuid,uuid,boolean)`. The API login has no access to the delivery functions or destination addresses. Set `PORTAL_MENTOR_WORKER_DATABASE_URL` for the dedicated login and run `python -m scripts.run_mentor_worker --risk-only` from a recurring job to refresh in-app signals. Use `--synthetic-outbox /absolute/private/directory` in the isolated development environment to exercise email with reserved recipient domains. Each run handles up to 100 due email follow-ups. For a long-running local worker, add `--interval-seconds 30`. The isolated demo uses synthetic email only.

An approved deployment can use `--smtp` with `PORTAL_GUARDIAN_SMTP_HOST`, `PORTAL_GUARDIAN_FROM` and, when required, `PORTAL_GUARDIAN_SMTP_PORT`, `PORTAL_GUARDIAN_SMTP_USER`, and `PORTAL_GUARDIAN_SMTP_PASSWORD`. Management records authorization against the Student ID and can revoke it. Existing guardian tasks require a new verified scheduling request before automated delivery. Email contains a generic callback request. Failed delivery is deferred for 15 minutes. SMTP uses a stable Message-ID. If SMTP accepts a message just before the worker loses its database transaction, a retry can deliver a duplicate.

### Management report definitions

Management reports use the selected Management role and institution. JSON and CSV use the same report query. Breakdowns expose aggregate rows for the applicable program, semester, department, course, stage, aging bucket or term. The existing Operations queues provide authorized item-level views.

Fee reports use the shared ledger after applied credits and refunds. Outstanding amounts count positive invoice balances and are grouped by due date. CSV uses integer paise; the dashboard formats the amounts in rupees. Monthly activity uses UTC calendar months and shows gross settlements separately from the net fee position. Result reports use the latest published version per student and term. The SGPA measure averages each published SGPA as a percentage of its recorded scale and excludes missing scores. Risk reports count distinct assigned students with open worker-generated alerts; a student can have both attendance and overdue-work risk. Staffing counts are per active role, so a multi-role employee can appear in multiple rows.

### Local Staff access and delivery

Provide a stable, high-entropy `PORTAL_STAFF_MFA_KEY` of at least 32 bytes to the Staff API and back it up securely. The database uses PostgreSQL pgcrypto to encrypt authenticator seeds. Enrollments require a current password and a valid authenticator code. Replacement requires an unused recovery code. A successful enrollment or replacement revokes existing Staff sessions.

For synthetic invitation and recovery delivery, set `PORTAL_DEMO_STAFF_INVITATION_DIRECTORY` and `PORTAL_DEMO_RECOVERY_DIRECTORY` to private paths in the isolated demo. Live invitations need `PORTAL_STAFF_INVITATION_SMTP_HOST`, `PORTAL_STAFF_INVITATION_FROM`, and an HTTPS `PORTAL_STAFF_INVITATION_SETUP_URL`, with SMTP authentication settings when required. Live recovery uses the existing `PORTAL_RECOVERY_SMTP_*` and `PORTAL_RECOVERY_FROM` settings. A verified Staff invitation email is required for recovery.

Scheduled finance reminders are opt-in per institution and placed in the Student Portal inbox the day after an invoice is due, then every seven days while a positive balance remains. The worker shares the manual reminder event key, which prevents duplicate reminders for the same invoice and date. Grant the dedicated worker `EXECUTE` on `portal.deliver_scheduled_fee_reminders()` and run with `--fee-reminders` to process enabled institutions.

Leave allocations apply to calendar days per employee, leave kind, and calendar year. Approved requests consume the allocation in each configured year. An adjustment cannot reduce the allocation below approved usage. Unconfigured leave kinds retain the existing approval workflow. Holiday calendars and carryover are separate policy decisions.

### Applicant email and provider inputs

The worker supports `--applicant-updates`. Grant its dedicated database login execution of `portal.next_applicant_update(boolean)` and `portal.finish_applicant_update(uuid,uuid,boolean)`. Synthetic deliveries use the `applicants` subdirectory of the configured outbox and only reserved recipient domains. Automated emails use a generic update message. The history records queued, retrying, delivered, failed, and manually logged contact. The worker retries failures after 15 minutes up to five attempts. A provider acceptance followed by a database failure can cause a duplicate on retry. The SMTP adapter keeps a stable Message-ID across retries.

- **Admissions SMTP** requires a verified From address, SMTP hostname and implicit TLS port, and authentication username/password if required. Configure `PORTAL_ADMISSIONS_FROM`, `PORTAL_ADMISSIONS_SMTP_HOST`, `PORTAL_ADMISSIONS_SMTP_PORT`, and optional `PORTAL_ADMISSIONS_SMTP_USER` and `PORTAL_ADMISSIONS_SMTP_PASSWORD`. Existing invitations, recovery, and guardian messages retain their own From and SMTP configuration.
- **Staff SSO** requires the tenant's chosen OpenID Connect provider, issuer or discovery URL, tenant or domain identifier, client ID, redirect URL, client authentication method, and a policy for linking the immutable provider subject to an existing verified Staff account. Client secrets belong in a secret store.
- **Calendar sync** requires the provider, calendar owner or resource ID, OAuth registration and redirect URL, authorized scopes, and rules for which interview details can be shared.
- **Payments** require the selected gateway, a sandbox merchant or account ID, supported currency and payment methods, API and webhook credentials kept in a secret store, and the test webhook URL. Confirm settlement, refund and reconciliation behavior in the sandbox.
- **SMS or WhatsApp**, if in scope, requires the provider sandbox, sender ID or business phone number, approved message templates, opt-in rules and a delivery webhook.

### Leave calendars and booking fee rules

HR can configure working weekdays and holiday exclusions by calendar year. Configured years count only working days toward approved leave balances. Unconfigured years use calendar days. A calendar cannot be changed after paid leave has been approved for the affected year. Manual year-end balance adjustments are available; automatic carryover and expiry are not configured.

Management can set a flat amount per booking or a daily rate per room or route, plus an invoice due-date offset. Daily pricing counts the start date and excludes the departure date. Existing invoices retain their original price. Early departure frees capacity and leaves shared-ledger credits or refunds to the existing finance workflow. Management may override the per-booking or daily rate for each active pickup stop. Due dates continue to use the route rule. Overrides apply to future allocations, and removed stops lose their overrides. Recurring billing remains open.

### Annual carryover and monthly logistics

HR can opt a calendar year into annual leave carryover. The synthetic form suggests a five-day cap and March 31 expiry, inclusive. Carryover uses unused regular allocation from the preceding year and does not compound. The receiving year needs a regular allocation record. Approvals apply carryover only to eligible leave days on or before expiry. The existing balance screen shows regular allocations and total approved usage.

Management can choose calendar-month billing for a room or route. The booking creates a prorated first-month invoice and snapshots the monthly rate and due offset. The worker issues subsequent calendar-month invoices, prorates the final month to the recorded departure date, and advances the cursor in the same transaction. Existing invoices remain intact. Releases or credits affecting an already issued invoice use the existing Finance workflow. Grant the isolated worker execution on `portal.bill_monthly_logistics()` and run it with `--monthly-logistics`.

## 10 December 2026: completion integration review

The 42-page finalized PDF is the requirements reference; the atomic inventory is `portal-completion-checklist.json`. Earlier status prose does not establish acceptance. Existing portal entities remain shared. No owner credentials belong in application code or browser configuration.

### Original Student UI adapters (no migration)

- Feedback uses the existing `teaching_feedback`, `faculty_ratings`, `faculty_templates` and `faculty_template_answers` records and 0073–0075 scoped functions. Account identity enforces one response; Management aggregate reports remain suppressed below five respondents. Custom question counts are read from the authenticated eligible template, not accepted from a hidden browser count. Survey writes go through the existing APIs.
- Support reply, resolution confirmation and feedback use the existing `support_tickets` and append-only `support_events` state machine. Student UI exposes reply only while in progress, closure only after Staff resolution, and one feedback entry after closure. The backend rechecks ownership and state, using a stable operation UUID for retries.
- A separately labeled synthetic QA Student is enrolled in existing test offerings for one-time survey acceptance; the four tester credentials and response slots are preserved. Technical support routing in the reserved synthetic institution targets the already authorized Support tester. No original Mac database connection is used.

### Preserved older integration work: proposed import, not deployed

The dirty `integration/abh-erp-shared-backend` worktree was snapshotted privately without altering its files. Its proposed 0081–0087 chain must pass clean-install, integration and restore tests before any hosted test upgrade:

| Revision | Shared records and behavior | Scope and acceptance gate |
|---|---|---|
| 0081 | Admission readiness, counselor selection and existing program/offering enrollment setup | Management routes counselors; assigned Admissions reads readiness; coordinator sets authorized offerings; no duplicate Student conversion |
| 0082 | Existing support category routes and responder grants | Management configures active institutional Support responders; ticket creation and escalation still enforce category and actor scope |
| 0083 | Program-to-department mapping, academic sections and membership links to existing Students | Management controls program department; department-scoped coordinator administers sections; match program/semester and reject foreign IDs |
| 0084 | Department targeting over the authoritative program/department mapping | Management and scoped publishers retain audience approval, recipient and export checks |
| 0085 | Opted-in external fee email policy, consent and delivery records against existing debt | No delivery without Student consent, institution enablement and outstanding balance; stable retries and reports; synthetic mail before production |
| 0086 | Interview calendar delivery state over existing interview records | Revision/cancellation-aware retries; scoped reporting; synthetic adapter before any live calendar credentials |
| 0087 | Existing legacy decision audit | Actor, record, outcome and timestamp coverage without publishing secrets or unapproved IP/device data |

Import review must preserve the current bounded three-connection Supabase pool, hidden SQL parameters, local Staff UI flag, original UI adapters, session-expiry handling, and the unchanged password/MFA policy for the four tester accounts. The hosted test database currently remains on 0080 until the review and isolated tests pass. Live provider verification remains open per `production-dependencies.md`.

### Student dashboard read batching

Four-user browser acceptance exposed a 15-second read timeout during the original dashboard's many parallel calls. Add a read-only `/me/ui-bootstrap` projection which authenticates once and calls the existing tenant-scoped services in one transaction. The frontend primes only its request-local Reader cache; no global response cache, new records or changed permissions. Keep the three-connection Supabase pool, use fixed bounded timetable ranges, and verify another institution's bootstrap is disjoint. Avoid loading chat message histories when the home page only needs contacts.

### Next increment: academic dates and holidays (STU-038)

The shared schema has dated teaching/exam sessions and HR leave calendars, but no authoritative Student academic dates/holidays. HR working-day exclusions must not be presented as Student holidays. Add one institution-scoped `academic_calendar_events` record with optional existing program/semester scope; reuse existing Student identities, program/department mappings, active Staff bindings, Student notifications and Staff audit events.

Coordinator authoring requires an assigned department and an explicitly mapped program. Management may author institution-wide entries. Draft → pending → publication requires Management review by someone other than the last editor. Publication freezes event content. Cancellation remains visible to Students only after a separate cancellation review; reject/return actions preserve the original published entry. Every mutation is transaction-locked, retry safe and audited. Student reads and notifications match institution, program and semester and exclude unpublished entries. Existing teaching and exam schedules remain their original records.

Normal UI: Staff Academic calendar draft/review controls and the original Student `/academics/calendar` components. Acceptance must include foreign/unassigned/Student write denial, independent review, repeat submissions, program/semester audience isolation, cancellation review, notifications, date validation, refresh and audit evidence. Run isolated migrations/tests before changing the dedicated Supabase test project. This design is a local development increment, not an approved production calendar policy.
