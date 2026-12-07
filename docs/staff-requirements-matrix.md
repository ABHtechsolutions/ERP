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
| S01 | Partial | Local Staff email/ID sign-in and role sessions. Staff recovery and MFA/SSO remain open. |
| S02 | Working | Active-role workspace, stale-token checks, and role revocation covered by the Staff integration tests. |
| S03–S06 | Partial | Role scopes, invitations, and management decisions are implemented for current workflows. Management operational queues are pageable. Eight institution-scoped reports cover students, teaching and attendance, staffing, admissions, fees, results, mentor risk and monthly activity. Reports support CSV export and applicable secondary grouping. Broader staff permissions, task assignment, and audit search remain open. |
| S07–S08 | Partial | Mentors can view academic profiles for assigned mentees, see attendance and overdue-work risk, and schedule private follow-ups. Management can configure the overdue-work threshold. Published result history, an auto-refreshing dashboard risk count and manual guardian follow-up records are available. The scheduled worker creates background Staff inbox alerts and processes authorized guardian email. Live SMTP and the recurring job require deployment configuration. |
| S09 | Working | Assigned faculty see published courses, enrollment counts, upcoming classes, pending attendance, assignment reviews, and marks entry. |
| S10 | Working | Staff submit syllabus, unit, lesson, media, and material edits. Independent authorized approval publishes the change through Student enrollment visibility. |
| S11 | Working | Class presets and per-student overrides save as atomic drafts. Complete rosters publish through the existing Student Portal workflow. Mentor risk notices and scoped published corrections are covered independently. |
| S12–S13 | Working | Assignment and quiz authoring, publication, student submission, and review have integration coverage. |
| S14 | Partial | Staff can review, reply, resolve, and reopen private course discussions within scope. Class analytics and performance alerts remain open. |
| S15–S17 | Partial | Scoped faculty marks entry, independent review, Exam Cell finalization, and Management publication. Other HOD restrictions and institutional grading policy remain open. |
| S18 | Working | Department-scoped exams, eligibility, ticket issuance, revocation, and protected download. |
| S19–S21 | Partial | Staff workspaces and assigned admissions pipeline. Public inquiry, applicant updates, and interview scheduling remain open. |
| S22 | Working | Synthetic offer acceptance, offline payment, enrollment, and one-use Student account activation. |
| S23–S24 | Partial | Invoices, proof review, receipts, reconciliation, and finance adjustments. Bulk workflows and live payment processing remain open. |
| S25–S27 | Partial | Faculty/timetable, HR decisions, and assigned support queues. Academic master data, leave policy/payroll exports, and remaining support workflows are open. |
| S28 | Working | Room and route allocation and shared fees, including capacity contention testing. |
| S29–S31 | Partial | Scheduled institution notices and workflow approvals/audit. More audiences, delivery reporting, additional approval types, and audit coverage remain open. |
| S32 | Missing | Staff-wide bulk operations and authorized institutional exports are not demonstrated. |
| S33 | Awaiting scope/dependencies | Placement, alumni, guardian policy, mobile app, and real external providers require pilot scope or configuration. |
| S34–S36 | Partial | Existing local regression, tenant boundary, backup restore, and shared demo evidence. Final release verification depends on the open workflows. |
