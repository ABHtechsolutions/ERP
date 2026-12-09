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

The invitation, recovery, admissions and guardian senders use the same implicit-TLS SMTP configuration checks as the preflight. Configure each enabled channel with its SMTP hostname, port, verified sender mailbox and paired authentication settings if the provider requires them. Invitations also need the public HTTPS account setup URL. A refused recipient is reported as a delivery failure. Delivery warnings identify the workflow without printing recipients, codes, or connection secrets. Synthetic API tests exercise invitation and recovery through a capture transport. Confirm receipt in a test mailbox under the institution's verified sender domain before launch.

For the full production scope, register the institutional OIDC client and account linking policy, authorize a calendar integration, and provision the payment sandbox including webhook signing. Obtain the audit retention period and any approved IP/device collection rules before enabling additional audit collection.

## Mac staging with manual recovery

Use a separate loopback-only process and separate PostgreSQL cluster. Set `PORTAL_ENV=local-staging`, `PORTAL_LIMITED_STAFF_LAUNCH=1`, `PORTAL_DEMO_ENABLED=0` and `PORTAL_STAGING_RECOVERY_DIRECTORY` to a private directory. Bind Uvicorn to `127.0.0.1` with `--no-proxy-headers`. This staging mode writes Staff recovery challenges for verified invitation addresses into private files instead of sending SMTP. The operator verifies the synthetic identity and passes along the code. Never expose this mode through a reverse proxy or use it in a hosted environment.

An authorized user administrator can issue an invitation, hand the ID and one-use code to the synthetic recipient, then activate the account after the recipient claims it.

The Mac verification at port 8012 used two synthetic institutions in `staff_launch_staging`. The backup was restored into a separate `student_portal_test` database in the same isolated cluster, and the full suite ran against the restore.
