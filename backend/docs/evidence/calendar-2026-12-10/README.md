# Academic dates and holidays acceptance

Migration: `0088_academic_calendar_events`. One shared institution calendar reuses programs, Student identities, active Staff bindings, notifications and audit. Existing timetable, exam, fee and HR records remain their original entities.

PASS: Management/assigned-program Coordination authoring; submitted drafts excluded from Student reads; separate-person Management publication; program/semester/tenant isolation; server-calculated UI actions; stable and concurrent retries; returned-draft revision; independent cancellation review and rejection; date-window validation; exact audit transitions; one Student notification per recipient/outcome. The restored cancelled event is read through the restricted application role.

Browser acceptance passed eight checks through the normal Staff and original Student screens. The same pending draft was resumed after correcting the harness's handling of the legitimately disabled single-role selector; no access policy was weakened. A separate clearly labeled synthetic reviewer was seeded only in the dedicated testing project. Original four tester permissions and credentials were preserved and all eight logins plus their 13 role dashboards/saves passed again.

Verification: 46 backend tests; 99 frontend tests; production build; targeted lint; populated 0080 upgrade preserving 115 existing tables; fresh synthetic restore including calendar rows; actual Supabase read-only snapshot restore matching 123 table counts, eight original tester logins, assigned role sets and cancelled calendar state. Stock PostgreSQL required removing only 912 Supabase `pg_attver` storage metadata statements in the restore copy. No source record was changed by the snapshot drill.

Institutional production calendar policy remains an explicit dependency. This acceptance does not establish whole-portal completion or live provider readiness. See `../../portal-completion-checklist.json` for every remaining criterion and `../../production-dependencies.md` for exact external inputs.

Staff session hardening passed normal browser checks for invalid credentials, locking stale controls during role transitions, and safe sign-in recovery after session revocation. API transport failures are bounded and show recovery guidance. This does not certify every role-specific business workflow.

Final four-user concurrent browser acceptance passed 34 checks after session hardening: original Student and Staff sign-ins, invalid Staff password rejection, all 13 assigned role dashboards, four profile saves through refresh, Professor marks/feedback visibility, and four saved profiles after backend restart. Each Student used an isolated browser context; all used the designated shared test database. This does not represent four separately hosted backend servers.
