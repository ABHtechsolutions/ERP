# Supabase testing checkpoint — 10 December 2026

## Verified hosted database

- Account: Fardeen-coder666; organization: ABH Portal Testing.
- Project reference: alqrcludmrgflocqwnzm.
- Project API origin: https://alqrcludmrgflocqwnzm.supabase.co.
- PostgreSQL session pooler verified with separate portal_owner and portal_app logins. Both roles are NOSUPERUSER and NOBYPASSRLS; portal_app cannot create roles or databases.
- Existing Alembic migrations applied through 0080_hod_department_workflows.
- Supabase's pgcrypto extension remains in extensions. Compatibility public.pgp_sym_encrypt(text,text) and public.pgp_sym_decrypt(bytea,text) functions delegate to it with invoker permissions and execute permission restricted to portal_owner. These were provisioned as deployment prerequisites; do not relocate Supabase's extension.
- The public schema was backed up before provisioning. A post-test portal archive was restored into a disposable stock PostgreSQL cluster: four Students, four Staff profiles and four acceptance submissions were recovered. The original archive is preserved; only Supabase-specific pg_attver column metadata (847 statements) was omitted from the disposable restore SQL. This is a stock-PostgreSQL portability check, not a hosted failover test.

## Hosted API acceptance

FastAPI ran locally through TestClient against the actual hosted PostgreSQL database, with demo mode disabled. This does not establish that a deployed backend or browser uses the same configuration.

58 API checks passed: all four Student logins, all four Staff logins, incorrect-password rejection, own profiles, profile saves, assigned Staff role selection, unauthenticated denial, Student token denial on Staff workspace, Professor assignment draft and publication, four Student PDF submissions, Professor grading, and Student retrieval. New application instances retained the saved profiles and grades using the existing sessions. A direct database query found four persisted submissions.

The four synthetic account pairs use separate generated Student and Staff passwords, stored in a private local credential file outside Git. Do not publish passwords, backend signing secrets, owner URLs or runtime URLs in this document.

## Still open

- Connect the team lead's original Student screens to the shared API models and commands without changing their design. The separate shared Student screen is not acceptance for this requirement.
- Verify browser behavior through those actual screens.
- Obtain access to the existing official website deployment; configure its runtime secrets and restricted backend connection; publish reviewed changes.
- Verify all four logins and saved changes through the official website before handing over credentials or calling it ready.
- Verify target-environment recovery and assign background-job and monitoring owners before launch.

The original Mac database and existing local pilot were not migrated or seeded. GitHub main was not changed by this checkpoint.
