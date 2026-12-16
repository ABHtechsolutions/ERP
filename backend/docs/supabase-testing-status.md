# Supabase testing status

## Current activation — 16 December 2026

The authorized owner connection confirmed revision 0088, then upgraded the designated shared test project to **0097_student_workflow_notices** after a private backup and portable restore verification. All 123 existing table hashes were preserved during migration. All four Student and four Staff logins passed; shared event registrations and existing Student sessions survived a backend restart. See [activation report](student-workflows-2026-12-16.md) for evidence and limits. The original Mac database was untouched.

## Historical read-only audit — 15 December 2026

The old 0080 wording below is a historical checkpoint, not the current migration report. The 0088 calendar delivery and hosted restore were verified on 10 December; see `evidence/calendar-2026-12-10`. On 15 December, a read-only connection to the designated Supabase test project found 123 portal tables, including academic sections, fee-email deliveries and academic-calendar events. A characteristic deployed function or table from **each of 0081–0088** was confirmed in the catalog; this does not substitute for reading the protected version record. The restricted application role cannot SELECT `public.alembic_version`, so its exact recorded revision is **NOT VERIFIED in this audit**; an authorized private owner/admin configuration is required for that read. Do not rerun migrations merely because of this stale document.

All nine identity/authentication tables without RLS deny SELECT to both Supabase `anon` and `authenticated` roles in this audit. They remain inside the trusted FastAPI boundary. This is not permission to expose runtime DB credentials or JWT secrets to browsers.

Local original `student_portal` databases are outside this audit and were not accessed or migrated. A forwarded report that another laptop is at 0080 must be verified on that laptop, backed up and restore-checked before upgrading an explicitly approved development copy.

## Historical initial checkpoint — 10 December 2026

## Verified hosted database

- Account: Fardeen-coder666; organization: ABH Portal Testing.
- Project reference: alqrcludmrgflocqwnzm.
- Project API origin: https://alqrcludmrgflocqwnzm.supabase.co.
- PostgreSQL session pooler verified with separate portal_owner and portal_app logins. Both roles are NOSUPERUSER and NOBYPASSRLS; portal_app cannot create roles or databases.
- At this initial historical checkpoint, migrations had reached 0080_hod_department_workflows; this was superseded by the later 0088 evidence.
- Supabase's pgcrypto extension remains in extensions. Compatibility public.pgp_sym_encrypt(text,text) and public.pgp_sym_decrypt(bytea,text) functions delegate to it with invoker permissions and execute permission restricted to portal_owner. These were provisioned as deployment prerequisites; do not relocate Supabase's extension.
- The public schema was backed up before provisioning. A post-test portal archive was restored into a disposable stock PostgreSQL cluster: four Students, four Staff profiles and four acceptance submissions were recovered. The original archive is preserved; only Supabase-specific pg_attver column metadata (847 statements) was omitted from the disposable restore SQL. This is a stock-PostgreSQL portability check, not a hosted failover test.

## Hosted API acceptance

FastAPI ran locally through TestClient against the actual hosted PostgreSQL database, with demo mode disabled. This does not establish that a deployed backend or browser uses the same configuration.

58 API checks passed: all four Student logins, all four Staff logins, incorrect-password rejection, own profiles, profile saves, assigned Staff role selection, unauthenticated denial, Student token denial on Staff workspace, Professor assignment draft and publication, four Student PDF submissions, Professor grading, and Student retrieval. New application instances retained the saved profiles and grades using the existing sessions. A direct database query found four persisted submissions.

The four synthetic account pairs use separate generated Student and Staff passwords, stored in a private local credential file outside Git. Do not publish passwords, backend signing secrets, owner URLs or runtime URLs in this document.

## Original UI checkpoint

The original Next.js route tree now uses FastAPI mode on local port 3028, with the same shared Supabase database as Staff on port 8028. Authentication, connected screen data and writes no longer use the legacy sample Writer. Existing styles and reusable UI components remain in use; data-contract differences and unsupported capabilities are explicit.

64 UI tests, 39 backend integration tests, the production build, targeted adapter lint and a fresh disposable-database migration/restore check pass. 34 four-account browser checks and 23 additional screen/download/session/chat checks pass. A read-only hosted query verified four UI-written profile markers and four Professor grades. Four profile markers remained available after the actual local backend restart.

Four simultaneous browser sessions exposed Supabase's 15-client session cap. The runtime now reuses three bounded connections per backend process with no overflow; the concurrent rerun passed. Database error parameters are hidden.

See [connection details, evidence and exact gaps](original-student-ui-connection.md). This is local testing, not an official public deployment or certification of every portal workflow. Older registration, calendar, discussion, campus, scholarship, meeting and survey screens still have the documented gaps. Original Mac PostgreSQL and GitHub main remain unchanged by this checkpoint.
