# Twelve Student workflows — implementation and verification

Implementation is complete for the eleven domain workflows below in the integration checkout. Student institutional SSO has a tested protocol and server-only UI handoff, but institutional activation remains partial. This report distinguishes local verification from shared deployment. No shared Supabase schema or original Mac database was changed.

| Workflow | Local status | Evidence / limits |
| --- | --- | --- |
| Institutional SSO | PARTIAL | Signed provider API tests: PKCE, nonce, expiry, replay, explicit linking, institution separation, unlink revocation; UI handoff implemented. Actual institutional provider and end-to-end SSO browser login not verified. |
| Attendance corrections | VERIFIED in isolated tests | Student request, idempotent duplicate/concurrent submission, scoped HOD review, corrected published mark, own visibility, application restart; both portal screen connections. |
| Event registration | VERIFIED in isolated tests | Registration window, capacity race, duplicates, cancellation; Staff publication and Student registration/refresh checked in browser. |
| Club memberships | VERIFIED in isolated tests | Pending request, Staff decision, cancellation, released capacity, private participation/history records. |
| Participation certificates | VERIFIED in isolated tests | No certificate before event completion and Staff confirmation; immutable issued name/title/reference; own protected PDF download. |
| Alumni profiles/community/referrals | VERIFIED in isolated tests | Opt-in directory, clearance review, draft privacy, moderation and referral publication; positive profile/referral browser flow passed. |
| Alumni mentorship/engagement | VERIFIED in isolated tests | Published mentorship campaign, capacity-controlled request, Staff acceptance and recorded participation; uses the same reviewed activity lifecycle. |
| Scholarships | VERIFIED in isolated tests | Own verified evidence, Finance review/proposal, separate Management award approval, fee ledger change only after approval; positive two-account browser flow passed. |
| Mentor appointments | VERIFIED in isolated tests | Assigned mentor, non-overlapping slots, slot race, booking, cancellation, atomic rescheduling, preserved original booking on failed move; positive booking browser flow passed. |
| Semester enrollment | VERIFIED in isolated tests | Scoped program/term window, Student request, academic approval and term record; positive browser flow passed. |
| Electives | VERIFIED in isolated tests | Published elective options, term enrollment prerequisite, capacity reservation/race and academic approval; one active elective request per term. |
| Course add/drop | VERIFIED in isolated tests | Scoped requests and approval; withdrawn access excludes active course reads, existing enrollment/history is retained, approved add can restore access. |

All eleven domain workflows remain BLOCKED for shared deployment until an authorized migration-owner connection and a pre-migration backup are available. Do not label this report proof of working Supabase deployment.

## Validation

62 backend tests, 102 frontend tests, type check and production build passed. Populated upgrade from 0080 to 0097 preserved hashes for all 115 baseline tables. A dump/restore check verified every new domain table as well as the existing baseline tables. Explicit new endpoint tests cover cross-institution denial.

Browser checks used a disposable database and isolated ports 3038/8038. Four Student accounts and four Staff accounts signed in successfully; each synthetic Staff account exposed its assigned 13 roles. All six updated Student pages and the Staff activity, mentor, scholarship, alumni and registration tools loaded. Browser actions and limitations are recorded in checks.json. A certificate PDF, all reschedule edge cases and full elective/add-drop transitions were exercised through API integration tests, rather than through complete browser scenarios.

## Persistence and screen updates

Writes commit to PostgreSQL before a success response. Relevant Student screens refresh every 15 seconds while visible and not actively editing a form, and on returning focus. This is periodic refresh, not a WebSocket or Supabase Realtime subscription. Existing Student UI components, layout and styling are retained.

## Safe deployment sequence

1. Obtain a private owner/migration configuration for the designated new Supabase test project. Never use the original Mac database or elevate portal_app.
2. Back up that test project and verify the backup can be restored before applying forward-only migrations.
3. Apply Alembic through 0097 with the owner role. Continue using portal_app for the application runtime.
4. Restart backend and frontend from the same integration commit; check /api/v1/auth/student-workflows returns ready=true.
5. Repeat all eight original shared tester logins and cross-portal save/refresh checks against Supabase.
6. For institutional SSO, privately configure all PORTAL_STUDENT_OIDC_* settings, use the frontend HTTPS callback /api/v1/auth/oidc/callback and explicitly provision authorized subject links. Do not automatically link by unverified email. Test the institution's real identity provider before activating its login option.

The optional configuration names are documented in backend/.env.example without secret values. No tester credentials were changed. GitHub main is outside the requested change scope.
