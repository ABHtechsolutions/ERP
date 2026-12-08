# Limited Staff launch

The approved scope is password and authenticator MFA, offline payment verification, interview calendar downloads, and portal notices. Live providers and optional messaging integrations are outside this launch scope.

## Configuration

- Set `PORTAL_LIMITED_STAFF_LAUNCH=1` and leave `PORTAL_DEMO_ENABLED` unset. The existing frontend is served at `/demo/staff`, and demo-only tenants and sandbox settlements remain disabled. Limited-launch mode refuses to start when demo mode is enabled.
- Provision stable `PORTAL_JWT_SECRET` and `PORTAL_STAFF_MFA_KEY` values through the deployment secret store. Back up encryption keys separately from database backups. Serve the portal through HTTPS.
- Use a dedicated database migration owner and the restricted `portal_app` API login. Run Alembic against the separately provisioned staging database and verify `/health`.
- Staff without MFA can sign in and select a role to enroll. Operational access remains blocked until enrollment and a new factor-verified sign-in. Review pre-existing legacy Student-side service grants separately and authorize only the accounts needed for launch. The limited launch does not alter legacy Student grants.
- Use an approved secure handoff for manual Staff invitations and account recovery if institutional SMTP is unavailable. Keep real external messaging jobs disabled until their senders and consent rules are approved. Assign an owner to each enabled background job.

## Release acceptance

1. With pilot role bindings and synthetic accounts, verify MFA enrollment, logout, revocation, and tenant isolation.
2. Submit and independently settle a synthetic offline payment. Verify the receipt, adjusted balance, and audit event. Confirm sandbox settlement is unavailable.
3. Reschedule an interview and verify the calendar file has the same event ID with a higher revision. Verify unauthorized downloads fail.
4. Review and publish portal notices. Verify recipient scope, schedule visibility, PDF attachment access, and read reporting.
5. Run the full integration suite against a disposable PostgreSQL database. Restore a synthetic staging backup and confirm migration and workflow integrity.
6. Before activating real accounts, confirm pilot roster, least-privilege grants, audit retention, HTTPS, database restore ownership, monitoring and job alerts in the target environment. Obtain approval before merging to main.

## Production configuration preflight

Run `python -m scripts.check_staff_launch` with the intended deployment environment loaded. Add `--mail RECOVERY`, `--mail STAFF_INVITATION`, `--mail ADMISSIONS`, or `--mail GUARDIAN` for each mail workflow enabled. The check reports missing settings without printing values or connecting to providers or PostgreSQL. A successful check confirms configuration shape only. Verify provider delivery and target staging separately.

For the full production scope, register the institutional OIDC client and account linking policy, authorize a calendar integration, and provision the payment sandbox including webhook signing. Obtain the audit retention period and any approved IP/device collection rules before enabling additional audit collection.
