# Staff Portal requirements traceability matrix

PDF references use printed document order, counted from page 1. All rows are proposed acceptance criteria. Existing capability identifies a candidate for reuse and does not establish end-to-end Staff completion.

| ID | PDF pages | Requirement and acceptance evidence | Baseline or dependency |
|---|---:|---|---|
| S01 | 27–28 | Sign in by email or staff ID. Verify valid, invalid, inactive, throttled, optional MFA/SSO and password recovery paths. | Shared auth and sessions. Staff identity and provider policy pending. |
| S02 | 26–28, 34–35 | Select an assigned active role. Verify menus, API decisions and data scope change together, stale tokens fail and disabled roles are unavailable. | Scoped role bindings proposed. |
| S03 | 26–27, 34–35 | Test view, create, edit, delete, approve, publish and export by institution, department, offering, batch and student. | Existing tenant context and policies need per-table review. |
| S04 | 33–35 | Filter staff by role, department and status. Verify invite, password setup, profile verification, activation, reset, permission change and revocation. | Reuse users, memberships and account setup. |
| S05 | 28–29 | Verify management KPIs and drilldowns for admissions, courses, students, staffing, attendance, risk, grades, fees and approvals. | Requires scoped domain projections. |
| S06 | 29, 39–40 | Verify management can review authorized approvals, assign tasks, export reports and search audit activity. | Requires approvals, reporting and audit. |
| S07 | 29–30 | Show assigned mentees, risk, attendance, academic progress, fee status and due actions. Verify former and unrelated students are excluded. | Reuse shared student, attendance, results and finance projections. |
| S08 | 30 | Verify Student 360, counseling notes, meetings, follow-ups, student/guardian communication and closure. | Guardian policy and narrower case scope. |
| S09 | 30–31 | Verify professor overview shows assigned courses, students, classes, grading, pending marks and attendance. | Reuse offerings, timetable and assessment services. |
| S10 | 4–6, 31–32, 35–36 | Verify course drafts, syllabus, units, lessons, media, authorized review and enrollment-based visibility. | Reuse learning tables. Draft and publication policy pending. |
| S11 | 6, 31–32, 36 | Verify attendance draft, bulk marking, publication, low-attendance alerts and authorized correction, including blocked unassigned writes. | Existing drafts and corrections. Policy version needed. |
| S12 | 5–6, 31, 36 | Verify assignment configuration, publication, student submission, faculty grading, feedback, return and notifications. | Existing assignment authoring and reviews. |
| S13 | 5–6, 31–32 | Verify quiz questions, timer, publish, attempts, grading and isolation of answer keys. | Existing quiz authoring and delivery. |
| S14 | 10, 31 | Verify class analytics, scoped performance alerts, course notices and discussion moderation. | Reuse learning and notifications. |
| S15 | 32, 35–36 | Verify assistant can teach and submit marks within allocated sections. Deny independent final release, unauthorized curriculum edits and leave approval. | Assistant role policy and approval routing. |
| S16 | 26, 32, 35–36 | Verify department-scoped HOD review, curriculum changes, authorized leave decisions and marks review. | Explicit delegated permission required. |
| S17 | 6, 32–33, 36 | Verify marks draft, HOD/exam review, management approval, release to students and eligible revaluation. | Reuse term results, result lines and revaluations. |
| S18 | 21, 33, 36 | Verify exam scheduling, registrations, hall-ticket eligibility, issue, and protected download. | Existing exam and hall-ticket services. |
| S19 | 32–33 | Verify Admin Staff dashboards show task queues and actions only for assigned operational functions. | Separate operational grants. |
| S20 | 2–4, 36–37 | Verify inquiry capture, counselor assignment, communication history, reminders and lead pipeline transitions. | Admissions records proposed. |
| S21 | 3–4, 37 | Verify application number, document review/re-upload, eligibility, interview, selection, waitlist/rejection, offer and status notices. | Admissions workflow; reuse applicable document controls. |
| S22 | 4, 37 | Verify accepted offer, payment verification and idempotent conversion to a shared Student record, membership and LMS access. | Reuse student identities, enrollments and finance. |
| S23 | 6–7, 33, 38 | Verify invoice, payment link, proof/review, receipt, reconciliation, due reminders and defaulter reports. | Existing fee invoice, payment and offline proof review. |
| S24 | 38–39 | Verify concessions, scholarships, refunds and discounts require configured approval and preserve the transaction trail. | Finance policy and approvals. |
| S25 | 4–5, 26, 33, 35 | Verify coordinator can manage term delivery, batches, rooms, faculty allocation and timetable publication within scope. | Existing courses, offerings, sessions; allocation model proposed. |
| S26 | 33 | Verify HR can onboard staff, manage staff leave and record payroll inputs within HR scope. | HR policies and data restrictions. |
| S27 | 7–8, 23, 33 | Verify ticket routing, assignment, response, escalation, resolution, student confirmation and feedback. | Existing support tickets/events and routes. |
| S28 | 5, 8, 33 | Verify hostel room and transport route allocation and fees appear through shared student and finance records. | Operational allocations proposed. |
| S29 | 7, 26–27, 38–39 | Verify audience controls, scheduled notices, attachments, institution-wide approval and delivery/read reports. | Shared notices and outbox, external channels depend on provider policy. |
| S30 | 11, 39 | Verify create, route, review, approve, reject and request-changes; decisions enforce eligibility, version and exactly-once execution. | Approval and audit model proposed. |
| S31 | 11, 40 | Verify critical changes, exports, protected downloads and login failures are audited. Include actor, role, outcome, timestamps and redacted changes. | Audit model and retention policy. |
| S32 | 11, 29–30, 35, 39 | Verify scoped bulk operations and exports, with permissions reapplied for each item. Include institutional PDF/Excel reports where required. | Reporting and export controls. |
| S33 | 8–12, 41 | Confirm release allocation for placement, alumni, guardian access, mobile app and external channels. Track deferred work explicitly. | PDF distinguishes overall platform and first Staff release. |
| S34 | 12–25, 36–37 | Verify Student Portal regressions from login through support, with staff changes visible only following authorized publication. | Existing regression suite plus integration scenarios. |
| S35 | 26–27, 34–35, 40 | Verify denial across institutions and between roles and scopes within one institution for UI, API, downloads and database access. | Required before security sign-off. |
| S36 | Project mandate | Verify backup restore, clean install, integration upgrade and data retention, then demonstrate both logins through one localhost app. | Restored backup verified. Staff implementation and demo pending. |

## Current gap audit

These assessments are for the local Staff release. “Working” describes the verified local acceptance path. “Partial” means at least one acceptance criterion is still open. External dependencies do not waive the corresponding acceptance criteria.

| IDs | Status | Evidence or open work |
|---|---|---|
| S01 | Partial | Staff email/ID sign-in, verified-address password recovery, TOTP, authenticator replacement with one-use recovery codes, and session invalidation. 0076 adds OIDC for explicitly linked Staff accounts using an isolated signed test provider. Live institutional verification remains open. |
| S02 | Working | Active-role workspace, stale-token checks, and role revocation covered by the Staff integration tests. |
| S03–S06 | Partial | Role scopes, invitations, and management decisions are implemented for current workflows. Management operational queues are pageable. Nine institution-scoped reports cover students, teaching and attendance, staffing, admissions, fees, results, mentor risk and monthly activity. Reports support CSV, PDF, and Excel export and applicable secondary grouping. Migration 0063 adds active faculty allocations with offering drill-down, course performance, and searchable Management audit with filtered CSV. Migration 0064 adds program-to-semester-to-student reporting. 0067 adds independently approved, institution-scoped restrictions on invitations, targeted notice publishing, and selected exports. 0068 adds faculty workload by person from teaching allocations and session records. 0071 adds Staff directory search, status and role filters, and filtering by explicitly assigned departments. 0072 adds Management task assignment and assignee completion with audit events. 0073 adds enrolled Student teaching ratings and aggregate Management review by published offering, with results suppressed below five responses. 0074 adds instructor-specific rating surveys for active faculty allocations, one response per enrolled student and instructor per offering, and Management-only aggregate review. 0075 adds Management publication of custom rating questions for an assigned instructor and offering, a response deadline, one submission per eligible student, and question-level aggregates after five responses. Permission configuration for other actions remains open. |
| S07–S08 | Partial | Mentors can view academic profiles for assigned mentees, see attendance and overdue-work risk, and schedule private follow-ups. Management can configure the overdue-work threshold. Published result history, an auto-refreshing dashboard risk count and manual guardian follow-up records are available. The scheduled worker creates background Staff inbox alerts and processes authorized guardian email. Live SMTP and the recurring job require deployment configuration. |
| S09 | Working | Assigned faculty see published courses, enrollment counts, upcoming classes, pending attendance, assignment reviews, and marks entry. |
| S10 | Working | Staff submit syllabus, unit, lesson, media, and material edits. Independent authorized approval publishes the change through Student enrollment visibility. |
| S11 | Working | Class presets and per-student overrides save as atomic drafts. Complete rosters publish through the existing Student Portal workflow. Mentor risk notices and scoped published corrections are covered independently. |
| S12–S13 | Working | Assignment and quiz authoring, publication, student submission, and review have integration coverage. |
| S14 | Partial | Staff can review, reply, resolve, and reopen private course discussions within scope. Migration 0063 adds published course aggregates for attendance, due work and best scored quiz attempts. Migration 0064 adds scoped student-level course analytics. 0069 adds configurable institution thresholds for quiz and published marks indicators. Background notification of these indicators and Staff-triggered interventions from the offering roster remain open. |
| S15–S17 | Partial | Scoped faculty marks entry, independent review, Exam Cell finalization, and Management publication. Other HOD restrictions and institutional grading policy remain open. |
| S18 | Working | Department-scoped exams, eligibility, ticket issuance, revocation, and protected download. |
| S19–S21 | Partial | Assigned admissions pipeline, public inquiry routing, interview scheduling and rescheduling, protected and audited offer PDF, and expiring applicant status access. An applicant communication history and synthetic delivery are available. Live email, calendar sync, and additional funnel operations remain open. |
| S22 | Working | Synthetic offer acceptance, offline payment, enrollment, and one-use Student account activation. |
| S23–S24 | Partial | Invoices, proof review, receipts, reconciliation CSV, finance adjustments, atomic bulk invoicing with preview, and opt-in scheduled portal reminders. Invoice-detail exports are available. External reminders and gateway sandbox integration remain open. |
| S25–S27 | Partial | Faculty/timetable, HR decisions, and assigned support queues. Approved payroll CSV with audit is available. Calendar-day leave balances and HR adjustments are available. Academic master data and remaining support workflows are open. |
| S28 | Working | Room and route allocation and shared fees, including capacity contention testing. |
| S29–S31 | Partial | Scheduled institution notices and workflow approvals/audit. Program, allocated course and assigned mentee portal notices support scheduling and delivery/read counts; PDF attachments work for targeted notices and institution-wide approvals (0058). External channels remain open. |
| S32 | Partial | Finance bulk invoicing and reconciliation CSV, approved payroll CSV, and Management report exports are available. General bulk communications and remaining institutional exports are open. |
| S33 | Awaiting scope/dependencies | Placement, alumni, guardian policy, mobile app, and real external providers require pilot scope or configuration. |
| S34–S36 | Partial | Existing local regression, tenant boundary, backup restore, and shared demo evidence. Final release verification depends on the open workflows. |

### Remaining workflows and verification

| Requirements | Screens and endpoints | Scope and migrations | Acceptance coverage or remaining dependency |
|---|---|---|---|
| S01–S04, S19 — Staff access | Staff sign-in recovery; Authenticator; Staff accounts; Privileged roles. Staff `/auth/recovery`, `/auth/mfa`, `/invitations`, and `/privileged-roles`. | Verified invitation address; user-admin requests and independent Management decisions; 0045–0047. | `test_staff_onboarding.py` covers separation, expiry, one-use recovery, TOTP replay, and session invalidation. 0067 checks the active role and institution when applying approved action restrictions. 0071 filters Staff accounts before pagination and checks department scope across institutions. OIDC requires the actual institutional provider registration and provisioned issuer/subject links for production. Synthetic acceptance covers signed tokens, expiry, nonce, replay, local MFA, tenant mismatch, and role and link revocation. Invitation and recovery tests exercise the SMTP path with a synthetic capture transport, including refusal and recovery completion. Live mail requires verified sender mailboxes, implicit TLS SMTP settings, and the public invitation setup URL. |
| S20–S22 — Admissions | Applicant inquiry and status forms; Staff interview and protected offer PDF; public program/inquiry endpoints and scoped interview, PDF, and status-code routes. | Management routes inquiries; only assigned Admissions staff schedule and issue status codes; 0048. | `test_staff_admissions.py` covers routing, tenant isolation, rescheduling, protected PDF, token rotation, and existing enrollment. Authorized iCalendar downloads are available for scheduled interviews. 0057 queues applicant email on website intake, stage changes, and interview changes. The scoped history shows delivery status and manual contact. Production delivery needs a verified sender and mail configuration. 0060 gives calendar downloads stable event IDs, timestamps and revision sequences after rescheduling. Live calendar-provider sync remains open. |
| S23–S24, S32 — Finance | Finance ledger bulk preview and issue, reconciliation CSV, and Management reminder policy. | Finance-only invoice writes; Management-only scheduler policy; 0049–0050. | `test_staff_finance.py` covers rollback, retry, ledger consistency, reminder deduplication and export. Invoice-detail CSV exports are scoped, date-filtered, and audited (0055). Gateway sandbox adapter, signed provider events, and external reminders remain open. |
| S26–S28, S32 — HR, logistics, support | HR Payroll inputs CSV. Leave balance views and adjustments. Flat/daily lodging and route pricing, stop overrides, scoped support escalation, and student confirmation and feedback are implemented. | HR or Management can export approved inputs; 0051. HR manages calendar-day allocations and staff see their own balances; 0053. Future balance and fee policies must be institution-scoped. | `test_staff_operations.py` covers approved-only payroll export, denied employee access, and tenant isolation. Insufficient leave balance blocks approval. Support can escalate a ticket to an active Staff responder registered for the same category (0056). 0059 adds HR working days and holidays by calendar year and Management flat/daily room and route fee rules. 0060 adds stop overrides and verifies escalation through student closure and Staff-visible feedback. 0062 adds opted-in leave carryover and expiry plus recurring hostel and transport charges using rate snapshots. Additional escalation policies remain open. |
| S29–S32 — Communications and audit | Existing notices, inboxes, operations approvals and audit screens. Protected offer downloads and Management, Finance, and payroll CSV exports now add audit entries. Program, course and mentee portal targeting, scheduling, and delivery/read counts are available. External channels, general bulk actions and complete audit coverage remain open. | 0052 records scoped report and offer access. 0054 enforces institution, assigned course and mentee scopes. External channels need configured sandbox providers. | Existing role, mentoring, finance and payroll audit checks cover the delivered workflows. The existing Staff session test verifies scheduled visibility, audience isolation and read counts. Multi-audience portal batches are atomic and reapply role and audience scope per notice. The recent delivery CSV uses the same scope and records an audit event (0057). 0058 audits attachment creation/download, protected admission document and calendar downloads, and counts failed Staff sign-ins by institution and UTC day. 0061 adds Management-visible audit records for legacy document and leave proof downloads. 0070 adds Management batch targeting by program and semester, using existing Student records and delivery/read reporting. Department targeting requires an authoritative student-to-department mapping. Additional legacy actions, IP/device attribution, and retention policy remain open. |

### Mac staging role sweep

Local staging on port 8012 returned 112 successful role-scoped GET responses across all 13 Staff roles after the faculty assignment review fix. The sweep used a temporary MFA-enrolled account and checked that switching roles invalidated the previous access token and that non-Management roles could not open audit. The full disposable-database suite passed all 33 tests. The role sweep checks access and screen data; the regression suite exercises supported write workflows.

Staff PDF release gaps include:

- Pages 28–29 and 39–40. Federated sign-in, faculty workload and feedback, task assignment, institutional PDF/Excel reports, and approved IP/device attribution and retention.
- Pages 30–32. Mentor fee, quiz, and marks alerts are available in the portal. Background inbox delivery for these new indicators and institution-configured score thresholds remain open. Batch reporting groups students by program and current semester. A separate intake-year or section cohort is not represented by the current schema. The Staff Assessment authoring tool now exposes assignment and quiz draft editing, publishing, previews, and assignment policies through the existing faculty-scoped API. The legacy authoring UI also remains available.
- Pages 33–36. Batch/section administration, a configurable action-permission editor, and expanded Staff directory filters and profile fields. Existing fixed role and assignment scopes apply.
- Pages 37–39. Live interview-calendar sync, online payment gateway verification, production email and optional SMS/WhatsApp, and department/batch announcement targeting. Portal delivery, read counts, existing notices, and PDF attachments are available.

### Reporting verification (0063)

| Requirements | Screen, endpoint and scope | Acceptance evidence |
|---|---|---|
| S03–S06 | Management **Faculty allocations** and offering drill-down, `/api/v1/staff/reports/faculty-allocations` and `/export`, active faculty in the same institution. | `test_staff_teaching.py` checks assigned faculty, export and denial to non-Management. |
| S07–S08, S32 | Mentor **Mentee progress**, `/api/v1/staff/reports/mentee-progress` and `/export`, current Mentor binding and assigned learners only, with a semester filter. | `test_staff_workspace.py` checks the assigned roster, semester filtering and CSV content. |
| S14 | **Course performance**, `/api/v1/staff/reports/course-performance` and `/export`, institution for Management and current offering or department allocations for teaching roles. | `test_staff_teaching.py` checks teaching and Management scopes, Student denial and the distinction between draft and published attendance. |
| S05, S29–S32 | Management **Audit log**, `/api/v1/staff/audit` and `/audit-summary.csv`, with scoped filtering and pagination. | `test_staff_teaching.py` checks matching report-export events, filtered CSV and denial to faculty. |

Migration `0063_staff_reporting` applied successfully on a fresh disposable PostgreSQL database. The full Staff and Student synthetic integration suite passed all 34 tests.

### Student reporting verification (0064)

| Requirements | Staff screen, endpoint and scope | Acceptance evidence |
|---|---|---|
| S03–S06 | Management **Student batches** drills from program and current semester to roster and published course history. Reports `student-batches`, `batch-students` and `student-academics` and their CSV exports are institution-scoped. | Teaching and workspace tests verify group counts, required filters, active-role denial, and foreign program and student IDs returning no records. |
| S07–S08, S32 | Mentor **Mentee progress**, **Mentee fee and academic alerts**, and **Student 360** show an overdue balance indicator and academic counts for assigned mentees. Reports `mentor-alerts` and `mentee-course-history` expose the scoped detail. | Teaching tests verify a settled invoice clears the flag, a higher quiz retake clears the quiz flag, a published low mark stays visible, and other students cannot be opened. |
| S14 | **Course performance → View students** uses `course-students` for the selected offering and current teaching scope. Attendance, due work, best submitted quiz scores and the latest published marks with known denominators are reported. | Teaching tests verify allocations, Mentor denial for the faculty roster and Student denial for course reporting, and visible published attendance and scores. |

The new quiz and marks indicators flag scores below 40% for review. The quiz indicator uses the best submitted attempt per published quiz. The marks indicator uses the latest published result version and skips marks without a usable denominator. Mentors see fee flags without amounts or payment records. Migration `0064_student_reporting` and all 34 Staff and Student integration tests passed with disposable synthetic PostgreSQL.

### Integration branch release follow-up

| Area | Verified in this increment | Open acceptance or external dependency |
|---|---|---|
| Staff access | Existing recovery and role regression suite passed | Institution OIDC configuration and verified linking policy; production SMTP; configurable action permissions |
| Management | Existing institutional analytics and drill-downs export CSV, PDF and XLSX from the same scoped source. Integration tests check PDF content, Excel text handling and role denial. | Faculty workload and feedback reports; task assignment; browser download acceptance |
| Teaching and mentoring | Existing synthetic teaching and mentoring suite passed | Faculty interventions, configurable thresholds, background quiz/marks alert delivery, remaining HOD and grading rules |
| Admissions | Existing synthetic acceptance and enrollment regression passed | Live calendar and mail; remaining funnel paths and enrollment prerequisite messaging |
| Finance | Existing synthetic fee workflows passed | Selected payment gateway, sandbox credentials, signed provider events, and external reminder policy |
| Academic administration and operations | Existing synthetic operations suite passed | Batch/section administration, expanded Staff directory and escalation |
| Communications and audit | Existing scope and notice regression passed | Department and batch audiences, external providers, audit scope and institution retention policy |
| Launch | Fresh disposable PostgreSQL migrated to 0066. 35 backend tests, 43 frontend tests, type checks and production build passed. | Target deployment, pilot roster and grants, HTTPS, monitoring, job ownership and restore drill |

Management exports use the existing audited analytics route with the optional format query parameter. No schema change is needed for these formats.
