# Shared Supabase activation — 16 December 2026

The eleven domain workflows are activated on the designated shared Supabase test project through migration 0097. The original Mac database and GitHub main were not modified. Runtime remains portal_app; new tables remain owned by portal_owner. Institutional SSO is still PARTIAL pending actual institutional identity-provider settings.

A private backup was taken first. A portable local restore verified all 123 existing application table counts and the 0088 migration record. The original dump archives remain unchanged. The local restore copy excluded only Supabase-specific physical pg_attver column markers, which native PostgreSQL does not understand. Before/after migration hashes matched for all 123 existing tables.

All four existing Student logins and all four Staff logins passed against the upgraded shared database. Each Student could read the activated attendance, campus, mentor, scholarship, alumni and registration endpoints. Staff published a synthetic event; all four Students saw it and saved registrations; Staff read all four registrations back. All four Student sessions and saved registrations survived a controlled FastAPI restart.

Browser checks confirmed /shared-student?view=dashboard redirects to the original dashboard. Attendance, campus, mentor appointments, scholarships, alumni and registration pages all returned HTTP 200 with active workflows and no application errors. The frontend design is unchanged.

## Evidence and limits

See shared-activation.json for the redacted activation checks. The earlier isolated release passed 62 backend and 104 frontend tests, type check, production build, populated upgrade and backup/restore checks. The final batched readiness query additionally passed the targeted cross-institution regression test and restore checks.

Shared database writes in this activation were a representative Staff-to-four-Students event/registration scenario, not a complete repeat of every workflow transition in Supabase. Individual business transitions, concurrency and denial cases for the eleven workflows were exercised in isolated PostgreSQL integration tests. See checks.json and the tests listed below. Actual institutional SSO browser sign-in and remote execution on the manager's laptop are not verified.

## Eleven activated domain workflows

| Workflow | Implementation and isolated evidence | Shared activation |
| --- | --- | --- |
| Attendance corrections | Request, scoped HOD decision, published mark correction, duplicate/retry and restart tests | ACTIVE; endpoint/UI read verified |
| Event registration | Time window, capacity race, cancellation and readback | ACTIVE; Staff-to-four-Students writes and restart verified |
| Club memberships | Request, Staff approval/rejection, cancellation and released capacity | ACTIVE; catalog/participation endpoints available |
| Participation certificates | Confirmed attendance after event completion, protected own PDF | ACTIVE; certificate logic tested in isolated integration |
| Alumni profiles/community/referrals | Opt-in profiles, clearance review and moderated posts/referrals | ACTIVE; endpoint/UI read verified |
| Alumni mentorship/engagement | Published campaigns, capacity-controlled request and reviewed participation | ACTIVE; campaign schema and endpoints available |
| Scholarships | Owned verified evidence, Finance proposal, separate Management approval and fee ledger posting | ACTIVE; endpoint/UI read verified |
| Mentor appointments | Assigned mentor, occupied-slot privacy, cancellation and atomic rescheduling | ACTIVE; endpoint/UI read verified |
| Semester enrollment | Scoped window, request, academic approval and term record | ACTIVE; endpoint/UI read verified |
| Electives | Term prerequisite, eligibility, capacity race and approval | ACTIVE; registration endpoint/UI read verified |
| Course add/drop | Scoped approval, active-access withdrawal and retained academic history | ACTIVE; registration endpoint/UI read verified |

## Laptop setup

Pull integration/student-ui-fastapi, install the declared dependencies, save the privately supplied backend-runtime.env outside Git with permissions 600, then run from the repository root:

```sh
npm run portal:shared -- --env-file "$HOME/Downloads/backend-runtime.env"
```

Student: http://127.0.0.1:3028/login. Staff: http://127.0.0.1:8028/demo/staff. Staff institution code: abh-tester-pilot. Use the unchanged privately supplied tester logins. No local PostgreSQL, migrations or owner account is needed. The private four-file handoff instructions have been updated. The manager still needs to pull the branch and start the launcher on his own laptop.

Writes commit to PostgreSQL before success. Relevant Student screens refresh periodically while visible and not editing, plus on returning focus. This is periodic refresh, not a Supabase Realtime subscription.
