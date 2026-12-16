# Student workflow implementation checkpoint — 16 December 2026

This is an incremental backend foundation, not completion of the requested twelve workflows.

## Institutional SSO: PARTIAL

Student OIDC uses a separate provider configuration, explicitly provisioned issuer/subject links, PKCE, nonce and state validation, RS256 signature verification, short-lived one-use grants, active institution/member/account checks, Student-only sessions and revocation on unlink. No automatic account linking by email. Provider URLs must use HTTPS.

Migration 0089 creates links, exchange replay protection and restricted lookup functions. Runtime cannot provision links or bypass RLS. Session creation locks the linked identity and active account rows. The callback returns an identity_verified response with the finish endpoint; it does not finish browser sign-in automatically. The existing Student UI SSO handoff remains to be implemented and tested.

Configuration uses PORTAL_STUDENT_OIDC_ followed by INSTITUTION, ISSUER, AUTHORIZATION_URL, TOKEN_URL, JWKS_URL, CLIENT_ID, CLIENT_SECRET, CALLBACK_URL. Callback path: /api/v1/auth/oidc/callback. Start/status/finish are under /api/v1/auth/oidc. Keep all configuration private. The signed test-provider integration verifies successful login, unknown subject denial, wrong nonce, expired token, callback/grant replay denial, Staff token separation, link removal revocation and other-institution denial.

Institutional provider settings and credentials are unavailable. No claim of production SSO readiness.

## Other requested workflows

Attendance correction requests; event registration; club memberships; participation certificates; alumni profiles/community/referrals; alumni mentorship/engagement; scholarship applications/decisions; mentor appointments; semester enrollment; elective selection/approval; course add/drop: PARTIAL (existing UI/sample pieces, shared workflows still incomplete). No implementation changes to these eleven workflows in this checkpoint. Their missing acceptance criteria remain open in portal-completion-checklist.json.

## Shared database and deployment

Migration is tested only against a fresh disposable PostgreSQL database. Shared Supabase and original Mac database were not migrated or changed. Available shared credentials are restricted portal_app credentials; an authorized migration-owner configuration and shared database backup are still required before hosted migration. Do not substitute an elevated runtime account.

No new hosted write/persistence or eight-account browser tests have been completed for this checkpoint. Existing private test accounts and passwords were preserved. The original Student UI design is unchanged. GitHub main is excluded.

## Validation recorded for this checkpoint

Full disposable PostgreSQL suite: 55 passed. Populated upgrade from 0080 to 0089 preserved all 115 existing baseline table hashes. Backup/restore and restored migration-head checks passed. Frontend: 102 tests passed; type check and production build passed. No workflow is promoted to VERIFIED based only on these backend foundation tests.
