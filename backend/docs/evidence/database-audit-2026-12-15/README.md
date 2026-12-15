# Team-lead database audit reconciliation — 15 December 2026

| Finding | Result and action |
|---|---|
| Another laptop's student_portal is at 0080 | NOT VERIFIED here. No access to that laptop; the original Mac database was not accessed or upgraded. Verify its identity and backup/restore an approved copy before migration. |
| Hosted Supabase probably also 0080 | Not established by the stale document. Read-only probes found 123 portal tables and a characteristic object from each of 0081–0088. The runtime role cannot SELECT public.alembic_version; an owner/admin metadata read is still required for the exact recorded revision. No hosted migration was attempted. |
| Missing test database/URLs and NOCREATEDB owner | Fixed setup path: npm run test:backend creates its own private socket-only cluster and both test databases, restricted owner/app roles, test URLs, migrations and a restore drill. It uses the disposable cluster admin instead of elevating deployed application roles. Native tools exist on this Mac; other laptops need the listed prerequisites. |
| scripts imports fail without PYTHONPATH | Added pytest pythonpath configuration; direct pytest collection without PYTHONPATH found all 54 tests. |
| alembic check must pass after head upgrade | Not correct for this SQL-only migration environment. Reproduced on the already-upgraded disposable database: it fails because target_metadata is absent. Added a read-only MigrationContext/ScriptDirectory head checker, included in the runner, with tests refusing a real student_portal target in test mode. No fake ORM metadata or schema-drift suppression was introduced. |
| Nine auth/reference tables have RLS disabled | Confirmed baseline design; all nine deny SELECT to Supabase anon and authenticated roles. Trusted backend runtime credentials must stay private. No RLS, grants or authentication rules changed. |
| login_failures has no primary key | Baseline append-only indexed rate-limit log; no change required solely for this finding. |
| Runtime sees fewer than all tables | Least-privilege design. Current hosted catalog counts are recorded separately; these differ by schema revision from the forwarded report. |
| Constraints/indexes/pgcrypto | Current read-only catalog results recorded separately. No extension was relocated or constraint disabled. |
| backend/.demo/student-password | Added .demo/ to backend ignore rules; the password file is not tracked and was not printed, deleted or committed. Private dump patterns also ignored. |
| package-lock.json dirty on another laptop | Our checkout has no lockfile change. Their local edits cannot be inspected here and must be preserved; do not discard or blindly commit them. |

Verification: 54 backend integration/guard tests, 102 frontend tests, direct collection without PYTHONPATH, a populated 0080-to-0088 upgrade preserving 115 existing tables, and restored synthetic rows/head. Original PostgreSQL and GitHub main are outside mutation scope. The exact hosted version and the manager's actual local database remain open until authorized metadata access/evidence is supplied.

Read-only owner check (from backend): `python -m scripts.check_migration_head --env-file /private/path/owner.env --url-key PORTAL_MIGRATION_DATABASE_URL`. Only share the printed revision/result, never connection values. No production/private database can be repaired safely based solely on a forwarded report; backup and restore verification precede any approved upgrade.
