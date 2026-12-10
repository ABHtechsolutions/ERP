# Verified workflow checkpoint — 2026-12-10

This checkpoint does not certify either entire portal complete. `../../portal-completion-checklist.json` remains the atomic acceptance inventory; historical parent rows are not completion counts.

PASS: 45 backend tests on a fresh socket-only PostgreSQL database, 98 frontend tests, production build and targeted lint. The populated 0080 → 0087 upgrade preserves every pre-existing row across 115 tables. A synthetic-suite backup restores with matching counts and migration head.

PASS: the actual dedicated Supabase testing project's read-only repeatable snapshot restores into a separate native PostgreSQL cluster with all 122 table counts matching. All four Student and four Staff logins and their assigned role sets work against the restored copy. Stock PostgreSQL does not recognize Supabase's `pg_attver` storage metadata; only those 890 metadata statements were removed in the restore copy. Application columns, rows, functions and grants were preserved. The source database was not written during this drill.

PASS: 34 concurrent browser checks cover four Student logins, four profile writes and reloads, published Professor marks/feedback, four Staff logins, all 13 assigned roles, invalid Staff credentials, and four existing Student sessions after a healthy backend restart. Direct read-only Supabase checks confirm the four saved profiles and four published grades. An initial concurrency test exposed a dashboard read timeout; the corrected implementation batches existing scoped services in one transaction, primes only the request-local Reader, avoids unused chat history, retains a three-connection pool without overflow, and uses bounded checkout/dashboard budgets. Every bundled projection is tested against its original endpoint in separate institutions.

PASS: original Student UI acceptance covers course/faculty/custom surveys; support reply → resolution → confirmation → feedback; assignment draft → submission → resubmission history → protected current/historical PDF downloads; published 9/10 and feedback; day/week/month timetables, class details, reschedule/cancellation and CSV/ICS; fee structure PDF, transfer proof → Finance verification → protected receipt. The synthetic transfer's stored PDF hash matches the upload, exactly one payment is settled, paid amount is 12345 paise, and outstanding is zero.

PASS: Management Support routing, department mapping, Coordinator section creation/deactivation and Student fee-email opt-in/withdrawal have browser acceptance. Backend tests additionally cover counselor/readiness, section membership, department notice isolation, consent/current-balance reminder eligibility, CalDAV conditional-write retries/conflicts, and legacy decision auditing. Live calendar/email delivery remains unverified.

Staff UI asset URLs now include content digests, preventing stale feature bundles. Navigation and saves are mutually exclusive while pending, preventing a delayed save from overwriting the next screen. Authentication, role and institution checks remain server enforced.

Original Mac database: not accessed or modified. Original source worktrees and their dirty changes: preserved. GitHub main: not modified. All acceptance writes use the explicitly identified synthetic Supabase project or fresh disposable databases. No live payments or external messages were sent.

## Remaining work

The checklist still contains unresolved implementation and verification, including academic holidays/events, semester/elective/course-change requests, Student attendance-correction requests, broader discussion/community/scholarship/mentor-booking workflows, additional profile/attachment requirements and legacy screens. Staff parent requirements remain partial until every child acceptance criterion is independently reconciled. Live identity-provider, sender/calendar/payment/channel verification and target-environment launch checks require the exact inputs in `../../production-dependencies.md`. A synthetic pass does not establish production readiness.

Immediate saving means accepted backend writes persist in the shared PostgreSQL database and fresh reads see them. It does not imply automatic updates in an already-open browser.

## Local services and private handoff

Student UI: http://127.0.0.1:3028/login

Staff UI: http://127.0.0.1:8028/demo/staff

API health: http://127.0.0.1:8028/health

Both run as user LaunchAgents, independent of chat command sessions. Their identifiers are `com.abh.portal.backend` and `com.abh.portal.student`. Restart with `launchctl kickstart -k gui/$(id -u)/<identifier>`. Stop by `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/<identifier>.plist`; start again with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<identifier>.plist`.

Private runtime and tester files remain outside Git under `~/.config/abh-portal/shared-supabase/`: `backend-runtime.env`, `testers.json`, `tester-logins.txt`. Share credentials privately. The frontend uses the local FastAPI origin; FastAPI uses the shared Supabase PostgreSQL test database. Supabase database credentials never go into browser configuration.
