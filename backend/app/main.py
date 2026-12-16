import csv
import json
import os
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path as ApiPath, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.database import make_engine, set_identity
from app.core.pdf import text_pdf
from app.core.client_ip import client_ip
from app.modules import academic_calendar, student_registration, alumni_community, scholarships, mentor_appointments, campus_activities, staff_action_policy, student_oidc, staff_oidc, staff_reporting, student_campus
from app.modules import academic_records, account_setup, admissions, assessment_authoring, assignments, auth, exams_results, fees, learning, leave_requests, management_analytics, notifications, quizzes, staff, staff_accounts, staff_exams, staff_finance, staff_marks, staff_mfa, staff_operations, staff_teaching, staff_workflows, student_documents, student_services, students, support

bearer = HTTPBearer(auto_error=False)
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


class Dashboard(BaseModel):
    student: students.StudentProfile
    courses: list[learning.CourseSummary]
    attendance: academic_records.AttendanceSummary
    today: academic_records.Timetable
    upcoming_assignments: list[assignments.UpcomingAssignment]
    upcoming_quizzes: list[quizzes.Quiz]
    unread_notifications: int
    upcoming_exams: list[exams_results.Exam]
    recent_results: list[exams_results.Result]
    support_requests: list[dict]
    announcements: list[dict]
    fees_due_paise: int


def private_pdf(pdf: bytes, filename: str) -> Response:
    return Response(pdf, media_type="application/pdf", headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    })


def create_app(
    database_url: str | None = None, jwt_secret: str | None = None, *, demo_enabled: bool | None = None,
    staff_ui_enabled: bool = False
) -> FastAPI:
    if database_url is None or jwt_secret is None:
        load_dotenv()
    secret = jwt_secret if jwt_secret is not None else os.environ["PORTAL_JWT_SECRET"]
    if len(secret.encode()) < 32:
        raise ValueError("PORTAL_JWT_SECRET must contain at least 32 bytes of high-entropy secret data")
    engine = make_engine(database_url or os.environ["PORTAL_DATABASE_URL"])
    if demo_enabled is None:
        demo_enabled = (
            os.environ.get("PORTAL_ENV") == "development"
            and os.environ.get("PORTAL_DEMO_ENABLED") == "1"
        )
    if demo_enabled and (os.environ.get("VERCEL") or os.environ.get("PORTAL_ENV") == "production"):
        raise ValueError("Demo mode must not run on a hosted or production deployment")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            engine.dispose()

    limited_launch = os.getenv("PORTAL_LIMITED_STAFF_LAUNCH") == "1"
    walkthrough = os.getenv("PORTAL_LOCAL_STAFF_WALKTHROUGH") == "1"
    if walkthrough and (
        limited_launch or demo_enabled or os.getenv("PORTAL_ENV") != "local-staging"
        or engine.url.database != "staff_launch_staging" or engine.url.host is not None
        or not str(engine.url.query.get("host", "")).startswith("/private/tmp/abh-launch-stage.")
    ):
        raise ValueError("Staff walkthrough requires the isolated local staging database and launch mode disabled")
    if limited_launch and demo_enabled:
        raise ValueError("Limited Staff launch requires demo mode to be disabled")
    if limited_launch:
        staff_mfa.key()

    app = FastAPI(title="ABH Student Portal API", version="0.1.0", lifespan=lifespan)
    if demo_enabled or limited_launch or walkthrough or staff_ui_enabled:
        demo_root = Path(__file__).with_name("demo")
        app.mount("/demo/assets", StaticFiles(directory=demo_root / "assets"), name="demo_assets")

        @app.get("/demo", include_in_schema=False)
        def demo():
            html = (demo_root / "index.html").read_text(encoding="utf-8")
            for asset in ("portal.css", "portal.js"):
                url = f"/demo/assets/{asset}"
                digest = sha256((demo_root / "assets" / asset).read_bytes()).hexdigest()[:16]
                html = html.replace(f'"{url}"', f'"{url}?v={digest}"')
            return HTMLResponse(html, headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
                "X-Content-Type-Options": "nosniff",
            })

        @app.get("/demo/staff", include_in_schema=False)
        def staff_demo():
            page = (demo_root / "staff.html").read_text(encoding="utf-8")
            for asset, current_url in (("staff.css", "/demo/assets/staff.css"), ("staff.js", "/demo/assets/staff.js?v=4")):
                digest = sha256((demo_root / "assets" / asset).read_bytes()).hexdigest()[:16]
                page = page.replace(f'"{current_url}"', f'"/demo/assets/{asset}?v={digest}"')
            if limited_launch or staff_ui_enabled:
                page = page.replace("Local demo · Fictional data", "Staff workspace")
            if walkthrough:
                page = page.replace('<body class="staff-page">', '<body class="staff-page" data-walkthrough="true">')
                page = page.replace("Local demo · Fictional data", "Local walkthrough · Synthetic accounts")
            return HTMLResponse(page, headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
                "X-Content-Type-Options": "nosniff",
            })

        @app.get("/demo/applicant", include_in_schema=False)
        def applicant_demo():
            return HTMLResponse((demo_root / "applicant.html").read_text(encoding="utf-8"), headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
                "X-Content-Type-Options": "nosniff",
            })

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, error: RequestValidationError):
        details = [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": details})

    def authenticated(connection: Connection, credentials: HTTPAuthorizationCredentials | None, *, allow_setup: bool = False) -> auth.Identity:
        if credentials is None:
            raise auth.unauthorized()
        identity = auth.authenticate(connection, credentials.credentials, secret, demo_enabled)
        set_identity(connection, identity.institution, identity.user_id)
        if not allow_setup and account_setup.needs_setup(connection, identity.user_id):
            raise HTTPException(403, "Change your temporary password to continue.")
        return identity

    @app.get("/health")
    def health():
        try:
            with engine.connect() as connection:
                enforced = connection.execute(text("""
                    SELECT row_security_active('portal.students')
                       AND row_security_active('portal.programs')
                       AND row_security_active('portal.enrollments')
                       AND row_security_active('portal.lesson_progress')
                       AND row_security_active('portal.assignments')
                       AND row_security_active('portal.assignment_submissions')
                       AND row_security_active('portal.assignment_drafts')
                       AND row_security_active('portal.assignment_reviews')
                       AND row_security_active('portal.quiz_attempts')
                       AND row_security_active('portal.academic_settings')
                       AND row_security_active('portal.class_sessions')
                       AND row_security_active('portal.attendance_marks')
                       AND row_security_active('portal.leave_requests')
                       AND row_security_active('portal.notifications')
                       AND row_security_active('portal.exam_sessions')
                       AND row_security_active('portal.hall_tickets')
                       AND row_security_active('portal.term_results')
                       AND EXISTS (
                           SELECT 1 FROM pg_attribute
                           WHERE attrelid = 'portal.assignment_submissions'::regclass
                             AND attname = 'attempt_number' AND NOT attisdropped
                       )
                """)).scalar_one()
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable") from None
        if not enforced:
            raise HTTPException(503, "Database access controls unavailable")
        return {"status": "ok"}

    @app.get("/api/v1/auth/student-workflows")
    def student_workflow_readiness(response:Response):
        response.headers["Cache-Control"]="no-store"
        signatures=("portal.submit_attendance_request(uuid,uuid,text)","portal.join_campus_activity(uuid,boolean)",
            "portal.available_mentor_slots()","portal.own_scholarship_outcomes()","portal.alumni_review_queue()",
            "portal.student_registration_options()","portal.registration_configuration()","portal.student_workflow_notice()")
        try:
            with engine.connect() as connection:
                ready=connection.scalar(text("SELECT bool_and(to_regprocedure(q.signature) IS NOT NULL) FROM unnest(CAST(:signatures AS text[])) AS q(signature)"),{"signatures":list(signatures)})
            return {"ready":ready}
        except SQLAlchemyError:
            raise HTTPException(503,"The portal is temporarily unavailable") from None

    @app.post("/api/v1/auth/login", response_model=auth.Tokens)
    def login(body: auth.Login, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        peer = client_ip(request)
        return auth.login(engine, body, peer, secret, demo_enabled)

    @app.post("/api/v1/auth/refresh", response_model=auth.Tokens)
    def refresh(body: auth.Refresh, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return auth.rotate(engine, body.refresh_token, secret, demo_enabled)

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(credentials: Bearer):
        with engine.begin() as connection:
            identity = authenticated(connection, credentials, allow_setup=True)
            auth.revoke(connection, identity.session_id)
        return Response(status_code=204)

    def staff_identity(connection: Connection, credentials: HTTPAuthorizationCredentials | None,
                       *, allow_enrollment: bool = False) -> auth.Identity:
        if credentials is None:
            raise auth.unauthorized()
        identity = auth.authenticate(connection, credentials.credentials, secret, demo_enabled, staff=True)
        if limited_launch and not allow_enrollment and not staff_mfa.enrolled(
            connection, identity.institution, identity.user_id
        ):
            raise HTTPException(412, "Set up your authenticator before opening Staff tools.")
        return identity

    student_oidc_provider = student_oidc.Provider.configured()

    @app.get("/api/v1/auth/oidc")
    def student_oidc_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"institution": student_oidc_provider.institution if student_oidc_provider else None}

    @app.get("/api/v1/auth/oidc/start")
    def student_oidc_start():
        if student_oidc_provider is None:
            raise HTTPException(404, "Student SSO is unavailable")
        location, cookie = student_oidc.start(student_oidc_provider, secret)
        response = RedirectResponse(location, status_code=303, headers={"Cache-Control": "no-store"})
        response.set_cookie(student_oidc.STATE_COOKIE, cookie, max_age=300, secure=True, httponly=True, samesite="lax")
        response.delete_cookie(student_oidc.GRANT_COOKIE, secure=True, httponly=True)
        return response

    @app.get(student_oidc.CALLBACK)
    def student_oidc_callback(request: Request, code: Annotated[str, Query(max_length=4096)],
                            state: Annotated[str, Query(max_length=64)]):
        if student_oidc_provider is None:
            raise HTTPException(404, "Student SSO is unavailable")
        grant = student_oidc.callback(engine, student_oidc_provider, secret, request.cookies.get(student_oidc.STATE_COOKIE), code, state)
        response = JSONResponse({"status": "identity_verified", "next": "/api/v1/auth/oidc/finish"}, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        })
        response.delete_cookie(student_oidc.STATE_COOKIE, secure=True, httponly=True)
        response.set_cookie(student_oidc.GRANT_COOKIE, grant, max_age=180, secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/api/v1/auth/oidc/finish", response_model=auth.Tokens)
    def student_oidc_finish(body: student_oidc.Finish, request: Request, response: Response):
        if student_oidc_provider is None:
            raise HTTPException(404, "Student SSO is unavailable")
        response.headers["Cache-Control"] = "no-store"
        tokens = student_oidc.finish(engine, student_oidc_provider, secret, request.cookies.get(student_oidc.GRANT_COOKIE))
        response.delete_cookie(student_oidc.GRANT_COOKIE, secure=True, httponly=True)
        return tokens

    oidc_provider = staff_oidc.Provider.configured() if limited_launch else None

    @app.get("/api/v1/staff/auth/oidc")
    def staff_oidc_status(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"institution": oidc_provider.institution if oidc_provider else None}

    @app.get("/api/v1/staff/auth/oidc/start")
    def staff_oidc_start():
        if oidc_provider is None:
            raise HTTPException(404, "Staff SSO is unavailable")
        location, cookie = staff_oidc.start(oidc_provider, secret)
        response = RedirectResponse(location, status_code=303, headers={"Cache-Control": "no-store"})
        response.set_cookie(staff_oidc.STATE_COOKIE, cookie, max_age=300, secure=True, httponly=True, samesite="lax")
        response.delete_cookie(staff_oidc.GRANT_COOKIE, secure=True, httponly=True)
        return response

    @app.get(staff_oidc.CALLBACK)
    def staff_oidc_callback(request: Request, code: Annotated[str, Query(max_length=4096)],
                            state: Annotated[str, Query(max_length=64)]):
        if oidc_provider is None:
            raise HTTPException(404, "Staff SSO is unavailable")
        grant = staff_oidc.callback(engine, oidc_provider, secret, request.cookies.get(staff_oidc.STATE_COOKIE), code, state)
        response = RedirectResponse("/demo/staff?sso=1", status_code=303, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        })
        response.delete_cookie(staff_oidc.STATE_COOKIE, secure=True, httponly=True)
        response.set_cookie(staff_oidc.GRANT_COOKIE, grant, max_age=180, secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/api/v1/staff/auth/oidc/finish", response_model=auth.Tokens)
    def staff_oidc_finish(body: staff_oidc.Finish, request: Request, response: Response):
        if oidc_provider is None:
            raise HTTPException(404, "Staff SSO is unavailable")
        response.headers["Cache-Control"] = "no-store"
        tokens = staff_oidc.finish(engine, oidc_provider, secret, request.cookies.get(staff_oidc.GRANT_COOKIE), body.factor)
        response.delete_cookie(staff_oidc.GRANT_COOKIE, secure=True, httponly=True)
        return tokens

    @app.post("/api/v1/staff/auth/login", response_model=auth.Tokens)
    def staff_login(body: auth.StaffLogin, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        peer = client_ip(request)
        if walkthrough and peer not in {"127.0.0.1", "::1"}:
            raise HTTPException(403, "The Staff walkthrough is available only on localhost")
        return auth.login(engine, body, peer, secret, demo_enabled, staff=True)

    @app.post("/api/v1/staff/auth/mfa/setup")
    def prepare_mfa(credentials: Bearer, response: Response):
        if walkthrough:
            raise HTTPException(404, "Authenticator setup is unavailable in the local walkthrough")
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = staff_identity(connection, credentials, allow_enrollment=True)
            staff.activate(connection, identity)
            return staff_mfa.begin_enrollment(identity)

    @app.post("/api/v1/staff/auth/mfa/confirm")
    def confirm_mfa(body: staff_mfa.Enrollment, credentials: Bearer, response: Response):
        if walkthrough:
            raise HTTPException(404, "Authenticator setup is unavailable in the local walkthrough")
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = staff_identity(connection, credentials, allow_enrollment=True)
            staff.activate(connection, identity)
            return {"recovery_codes": staff_mfa.finish_enrollment(connection, identity, body, auth.PASSWORDS)}

    @app.post("/api/v1/staff/auth/refresh", response_model=auth.Tokens)
    def staff_refresh(body: auth.Refresh, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return auth.rotate(engine, body.refresh_token, secret, demo_enabled, staff=True)

    @app.post("/api/v1/staff/auth/logout", status_code=204)
    def staff_logout(credentials: Bearer):
        with engine.begin() as connection:
            auth.revoke(connection, staff_identity(connection, credentials, allow_enrollment=True).session_id)
        return Response(status_code=204)

    @app.put("/api/v1/staff/auth/password", status_code=204)
    def change_staff_password(body: account_setup.PasswordChange, credentials: Bearer):
        with engine.begin() as connection:
            identity = staff_identity(connection, credentials)
            set_identity(connection, identity.institution, identity.user_id)
            account_setup.change(connection, identity.user_id, body)

    @app.get("/api/v1/staff/workspace", response_model=staff.Workspace)
    def staff_workspace(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            return staff.workspace(connection, staff_identity(connection, credentials, allow_enrollment=True))

    @app.put("/api/v1/staff/workspace/role", response_model=staff.Access)
    def staff_select_role(body: staff.Selection, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            return staff.select_role(connection, staff_identity(connection, credentials, allow_enrollment=True), body.binding_id, secret)

    @app.get("/api/v1/staff/dashboard", response_model=staff.Dashboard)
    def staff_dashboard(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            return staff.dashboard(connection, staff_identity(connection, credentials))

    def active_staff(connection: Connection, credentials: HTTPAuthorizationCredentials | None,
                     allowed: tuple[str, ...] = (), *, capability: str | None = None) -> staff.Role:
        role = staff.activate(connection, staff_identity(connection, credentials))
        if allowed and role.code not in allowed:
            raise HTTPException(403, "This action is unavailable for the active role")
        require_staff_action(connection, capability)
        return role

    def require_staff_action(connection: Connection, capability: str | None) -> None:
        if capability and not connection.scalar(text("SELECT portal.staff_action_allowed(:capability)"),
                                                {"capability": capability}):
            raise HTTPException(403, "This action is restricted by institution policy")

    def teaching_access(connection: Connection, credentials: HTTPAuthorizationCredentials | None,
                        *, capability: str | None = None) -> None:
        try:
            identity = staff_identity(connection, credentials)
        except HTTPException as error:
            if error.status_code != 401:
                raise
            legacy = authenticated(connection, credentials)
            if connection.scalar(text("""
                SELECT EXISTS(SELECT 1 FROM portal.staff_profiles WHERE user_id=:user AND active)
            """), {"user": legacy.user_id}):
                raise HTTPException(403, "Sign in to the Staff Portal for teaching actions")
            return
        role = staff.activate(connection, identity)
        if role.code not in ("professor", "assistant_professor"):
            raise HTTPException(403, "Select an authorized teaching role")
        require_staff_action(connection, capability)

    def finance_access(connection: Connection, credentials: HTTPAuthorizationCredentials | None,
                        *, capability: str | None = None) -> None:
        try:
            identity = staff_identity(connection, credentials)
        except HTTPException as error:
            if error.status_code != 401:
                raise
            service_access(connection, credentials, "finance")
            if connection.scalar(text("SELECT EXISTS(SELECT 1 FROM portal.staff_profiles WHERE active)")):
                raise HTTPException(403, "Sign in to the Staff Portal for finance actions")
            return
        if staff.activate(connection, identity).code != "finance":
            raise HTTPException(403, "Select the Finance role")
        require_staff_action(connection, capability)

    @app.get("/api/v1/staff/approvals")
    def approval_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials)
            return staff_workflows.queue(connection)

    @app.post("/api/v1/staff/approvals", status_code=204)
    def request_approval(body: staff_workflows.ApprovalRequest, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials)
            staff_workflows.request_approval(connection, body)

    @app.put("/api/v1/staff/approvals/{approval_id}/decision", status_code=204)
    def approval_decision(approval_id: UUID, body: staff_workflows.ApprovalDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="approval_decisions")
            staff_workflows.decide(connection, approval_id, body)

    @app.get("/api/v1/staff/notifications")
    def staff_notifications(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials)
            return staff_workflows.inbox(connection)

    @app.put("/api/v1/staff/notifications/{notification_id}/read", status_code=204)
    def read_staff_notification(notification_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials)
            staff_workflows.mark_read(connection, notification_id)

    @app.get("/api/v1/staff/targeted-notices")
    def targeted_notice_report(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "mentor", "professor", "assistant_professor"))
            return staff_operations.rows(connection, """
                SELECT a.*,portal.staff_notice_pdf(a.id,false) IS NOT NULL AS has_attachment
                FROM portal.targeted_notice_report() a
            """)

    @app.get("/api/v1/staff/targeted-notices/export")
    def export_targeted_notice_report(credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "mentor", "professor", "assistant_professor"), capability="report_export")
            rows = staff_operations.rows(connection, "SELECT * FROM portal.export_targeted_notice_report()")
        fields = ("id", "title", "audience", "published_at", "recipients", "delivered", "read_count")
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(fields)
        for row in rows:
            writer.writerow(management_analytics.csv_label(row[field]) if isinstance(row[field], str) else row[field]
                            for field in fields)
        return Response(output.getvalue(), media_type="text/csv", headers={"Cache-Control": "no-store",
                        "Content-Disposition": 'attachment; filename="notice-delivery.csv"'})

    @app.get("/api/v1/staff/targeted-notices/batches")
    def targeted_notice_batches(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, """
                SELECT program_id,program,semester FROM portal.management_student_batches()
                ORDER BY program,semester,program_id
            """)

    def send_targeted_notice(connection: Connection, body: staff_workflows.TargetedNotice, document: bytes | None):
        staff_operations.run(connection, """
            SELECT portal.publish_targeted_notice_with_pdf(
                :id,:audience_code,:scope_id,:subject,:message,:schedule,:document,CAST(:semester AS smallint))
        """, {**body.model_dump(exclude={"attachment"}), "document": document})

    @app.post("/api/v1/staff/targeted-notices", status_code=204)
    def publish_targeted_notice(body: staff_workflows.TargetedNotice, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "mentor", "professor", "assistant_professor"), capability="targeted_notices")
            send_targeted_notice(connection, body, staff_workflows.notice_pdf(body.attachment))

    @app.post("/api/v1/staff/targeted-notices/bulk", status_code=204)
    def publish_targeted_notices(body: staff_workflows.TargetedNoticeBatch, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "professor", "assistant_professor"), capability="targeted_notices")
            document = staff_workflows.notice_pdf(body.attachment)
            for notice in sorted(body.notices, key=lambda item: item.id):
                send_targeted_notice(connection, notice, document)

    @app.get("/api/v1/staff/notices/{notice_id}/attachment")
    def staff_notice_attachment(notice_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials)
            document = connection.scalar(text("SELECT portal.staff_notice_pdf(:id,true)"), {"id": notice_id})
            if document is None:
                raise HTTPException(404, "Notice attachment unavailable")
        return private_pdf(document, "notice-attachment.pdf")

    @app.get("/api/v1/staff/audit")
    def staff_audit(credentials: Bearer, response: Response,
                    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
                    offset: Annotated[int, Query(ge=0)] = 0):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_workflows.audit(connection, q, offset)

    @app.get("/api/v1/staff/audit/sign-in-failures")
    def staff_sign_in_failure_report(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_sign_in_failure_report()")

    @app.get("/api/v1/staff/audit/legacy-downloads")
    def legacy_download_audit(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.legacy_download_report()")

    @app.get("/api/v1/staff/audit/legacy-decisions")
    def legacy_decision_audit(credentials: Bearer, response: Response,
                              offset: Annotated[int, Query(ge=0, le=100000)] = 0):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.legacy_decision_report(:offset)",
                                         {"offset":offset})

    @app.get("/api/v1/staff/audit-summary.csv")
    def export_staff_audit_summary(credentials: Bearer,
                                   q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
                                   offset: Annotated[int, Query(ge=0)] = 0):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="report_export")
            events = staff_workflows.audit(connection, q, offset)
            connection.execute(text("SELECT portal.audit_staff_report_access('audit_summary',NULL)"))
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("occurred_at", "role", "module", "action"))
        writer.writerows((row["occurred_at"].isoformat(), row["role"], row["module"], row["action"])
                         for row in events)
        return Response(output.getvalue(), media_type="text/csv", headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="recent-audit-activity.csv"',
        })

    @app.get("/api/v1/staff/mentees")
    def staff_mentees(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",))
            return staff_workflows.mentees(connection)

    @app.get("/api/v1/staff/mentees/{student_id}/academic-profile")
    def mentor_academic_profile(student_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",))
            profile = connection.scalar(text("SELECT portal.mentee_student_overview(:student)"),
                                        {"student": student_id})
            if profile is None:
                raise HTTPException(404, "Student is unavailable in your mentor workspace")
            indicators = connection.execute(text("""
                SELECT overdue_fee,low_quizzes,low_marks FROM portal.staff_mentor_indicators(:student)
            """), {"student": student_id}).mappings().one()
            return {**profile, **indicators}

    @app.get("/api/v1/staff/mentor-risk-alerts")
    def mentor_risk_alerts(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",))
            return staff_operations.rows(connection, "SELECT * FROM portal.mentees_at_risk()")

    @app.post("/api/v1/staff/management/guardian-authorizations/{student_id}", status_code=204)
    def register_guardian_authorization(student_id: UUID, body: staff_workflows.GuardianAuthorization,
                                        credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="guardian_policy")
            staff_workflows.require_ok(connection.scalar(text("""
                SELECT portal.manage_guardian_authorization(:student,:reference,:channel,:email,:expires_at,false)
            """), {"student": student_id, **body.model_dump()}))

    @app.post("/api/v1/staff/management/guardian-authorizations/{student_id}/revoke", status_code=204)
    def revoke_guardian_authorization(student_id: UUID, body: staff_workflows.GuardianAuthorizationRevocation,
                                      credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="guardian_policy")
            staff_workflows.require_ok(connection.scalar(text("""
                SELECT portal.manage_guardian_authorization(:student,:reference,NULL,NULL,NULL,true)
            """), {"student": student_id, **body.model_dump()}))

    @app.post("/api/v1/staff/mentees/{student_id}/guardian-followups", status_code=204)
    def staff_schedule_guardian_followup(student_id: UUID, body: staff_workflows.GuardianFollowup,
                                         credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",), capability="mentoring")
            outcome = connection.scalar(text(
                "SELECT portal.schedule_guardian_followup(:id,:student,:note,:follow_up_at,:channel,:authorization_reference)"
            ), {"student": student_id, **body.model_dump()})
            staff_workflows.require_ok(outcome)

    @app.get("/api/v1/staff/management/mentor-policy", response_model=staff_operations.MentorRiskPolicy)
    def mentor_risk_policy(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            policy = connection.execute(text("SELECT * FROM portal.mentor_risk_policy()")).mappings().one_or_none()
            if policy is None:
                raise HTTPException(403, "Management role is required")
            return dict(policy)

    @app.put("/api/v1/staff/management/mentor-policy", status_code=204)
    def save_mentor_risk_policy(body: staff_operations.MentorRiskPolicy, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="guardian_policy")
            if not connection.scalar(text("SELECT portal.set_mentor_risk_policy(:threshold)"),
                                     {"threshold": body.overdue_threshold}):
                raise HTTPException(403, "Management role is required")

    @app.get("/api/v1/staff/mentees/{student_id}/cases")
    def staff_mentor_cases(student_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",))
            return staff_workflows.mentor_cases(connection, student_id)

    @app.post("/api/v1/staff/mentees/{student_id}/cases", status_code=204)
    def staff_save_case(student_id: UUID, body: staff_workflows.MentorCase, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",), capability="mentoring")
            staff_workflows.save_case(connection, student_id, body)

    @app.put("/api/v1/staff/mentor-cases/{case_id}/resolve", status_code=204)
    def staff_resolve_case(case_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor",), capability="mentoring")
            staff_workflows.resolve_case(connection, case_id)

    @app.get("/api/v1/staff/management/support-routes")
    def support_route_settings(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return {
                "responders": staff_operations.rows(connection, "SELECT * FROM portal.support_route_responders()"),
                "routes": staff_operations.rows(connection, "SELECT * FROM portal.support_route_settings()"),
            }

    @app.put("/api/v1/staff/management/support-routes", status_code=204)
    def configure_support_route(body: support.CategoryRoute, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="approval_decisions")
            staff_operations.run(connection, "SELECT portal.set_support_route(:category,:responder,:enabled)", body.model_dump())

    @app.get("/api/v1/staff/support")
    def staff_ticket_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("support",))
            return [dict(row) for row in connection.execute(text("""
                SELECT t.id,t.subject,t.category,t.status,t.created_at FROM portal.support_tickets t
                JOIN portal.staff_actor() me ON (me.institution_id,me.user_id)=(t.institution_id,t.assignee_id)
                WHERE t.user_id<>me.user_id AND t.category<>'doubt'
                ORDER BY t.created_at DESC,t.id DESC LIMIT 100
            """)).mappings()]

    @app.get("/api/v1/staff/support/{ticket_id}")
    def staff_ticket_detail(ticket_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("support",))
            staff_workflows.require_support_ticket(connection, ticket_id, lock=True)
            return support.detail(connection, ticket_id)

    @app.post("/api/v1/staff/support/{ticket_id}/actions")
    def staff_ticket_action(ticket_id: UUID, body: support.TicketAction, credentials: Bearer, response: Response):
        if body.action not in ("reply", "resolved", "assigned"):
            raise HTTPException(422, "Select a Staff ticket action")
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("support",), capability="support")
            staff_workflows.require_support_ticket(connection, ticket_id, lock=True)
            return support.apply_action(connection, ticket_id, body)

    @app.get("/api/v1/public/admissions/{campus}/programs")
    def public_admission_programs(campus: Annotated[str, ApiPath(min_length=1,max_length=64)], response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            return staff_operations.rows(connection, "SELECT * FROM portal.public_admission_programs(:campus,:demo)",
                                         {"campus": campus.lower(), "demo": demo_enabled})

    @app.post("/api/v1/public/admissions/{campus}/inquiries", status_code=202)
    def public_admission_inquiry(campus: Annotated[str, ApiPath(min_length=1,max_length=64)],
                                 body: admissions.PublicInquiry, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        peer = client_ip(request)
        with engine.begin() as connection:
            outcome = admissions.submit_inquiry(connection, campus, body, peer, secret, demo_enabled)
        if outcome == "limited":
            raise HTTPException(429, "Try another inquiry later", headers={"Retry-After": "3600"})
        if outcome != "ok":
            raise HTTPException(404, "The selected program is unavailable for online inquiries")

    @app.put("/api/v1/staff/admissions/public-routes/{program_id}", status_code=204)
    def configure_public_admission(program_id: UUID, body: admissions.PublicRoute, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="admissions")
            staff_operations.run(connection, "SELECT portal.set_public_admission_route(:program,:counselor_id,:enabled)",
                                 {"program": program_id, **body.model_dump()})

    @app.get("/api/v1/staff/admissions/{admission_id}/communications")
    def applicant_communication_history(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.admission_communication_history(:id)",
                                         {"id": admission_id})

    @app.post("/api/v1/staff/admissions/{admission_id}/communications", status_code=204)
    def log_applicant_contact(admission_id: UUID, body: admissions.ApplicantContact, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            staff_operations.run(connection, "SELECT portal.log_admission_contact(:target,:id,:method,:details)",
                                 {"target": admission_id, **body.model_dump()})

    @app.get("/api/v1/staff/admissions/{admission_id}/interview")
    def admission_interview(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            rows = staff_operations.rows(connection, "SELECT * FROM portal.admission_interview(:id)", {"id": admission_id})
            return rows[0] if rows else None

    @app.get("/api/v1/staff/admissions/{admission_id}/interview.ics")
    def download_admission_interview(admission_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            event = connection.execute(text("SELECT * FROM portal.admission_interview_calendar(:id)"),
                                       {"id": admission_id}).mappings().one_or_none()
            if event is None:
                raise HTTPException(404, "Interview unavailable")
            connection.execute(text("SELECT portal.audit_admissions_download(:id,NULL,'interview_calendar')"),
                               {"id": admission_id})
        return Response(admissions.calendar_event(admission_id, event),
                        media_type="text/calendar", headers={"Cache-Control": "no-store",
                        "Content-Disposition": 'attachment; filename="admissions-interview.ics"'})

    @app.get("/api/v1/staff/admissions/{admission_id}/calendar-status")
    def admission_calendar_status(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            rows = staff_operations.rows(connection, "SELECT * FROM portal.admission_calendar_status(:target)",
                                         {"target": admission_id})
            if not rows:
                raise HTTPException(404, "Interview unavailable")
            return rows[0]

    @app.put("/api/v1/staff/admissions/{admission_id}/interview", status_code=204)
    def schedule_admission_interview(admission_id: UUID, body: admissions.Interview, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            staff_operations.run(connection,
                "SELECT portal.schedule_admission_interview(:id,:starts_at,:ends_at,:location)",
                {"id": admission_id, **body.model_dump()})

    @app.get("/api/v1/staff/admissions/{admission_id}/offer.pdf")
    def download_offer_letter(admission_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            row = connection.execute(text("SELECT * FROM portal.admission_offer_pdf_data(:id)"),
                                     {"id": admission_id}).mappings().one_or_none()
            if row is None:
                raise HTTPException(404, "Active admission offer unavailable")
            connection.execute(text("SELECT portal.audit_staff_report_access('admission_offer',:id)"),
                               {"id": admission_id})
        rupees, paise = divmod(row["fee_paise"], 100)
        return private_pdf(text_pdf([
            row["institution"], "Admission Offer", "", f"Applicant: {row['applicant']}",
            f"Program: {row['program']}", f"Proposed roll number: {row['roll_number']}",
            f"Admission fee: INR {rupees:,}.{paise:02d}", f"Application ID: {admission_id}",
            f"Offer expires: {row['expires_at']:%d %b %Y %H:%M %Z}", "",
            "Accept through the Applicant Portal using your separate one-use code.",
        ]), "admission-offer.pdf")

    @app.get("/api/v1/staff/admissions")
    def admission_pipeline(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management", "finance"))
            return admissions.listing(connection)

    @app.get("/api/v1/staff/admissions/programs")
    def admission_programs(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management", "academic_coordinator"))
            return admissions.programs(connection)

    @app.get("/api/v1/staff/admissions/counselors")
    def admission_counselors(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.admission_counselors()")

    @app.get("/api/v1/staff/admission-programs/{program_id}/offerings")
    def admission_course_plan(program_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",))
            return staff_operations.rows(connection, "SELECT * FROM portal.admission_course_plan(:program)",
                                         {"program": program_id})

    @app.get("/api/v1/staff/admissions/{admission_id}/readiness")
    def admission_readiness(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            readiness = connection.execute(text("SELECT * FROM portal.admission_readiness(:target)"),
                                           {"target": admission_id}).mappings().one_or_none()
            if readiness is None:
                raise HTTPException(404, "Applicant unavailable")
            return readiness

    @app.post("/api/v1/staff/admissions", status_code=204)
    def create_admission(body: admissions.Lead, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"), capability="admissions")
            admissions.create(connection, body)

    @app.put("/api/v1/staff/admissions/{admission_id}/counselor", status_code=204)
    def assign_admission(admission_id: UUID, body: admissions.CounselorAssignment, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="admissions")
            admissions.assign(connection, admission_id, body.counselor_id)

    @app.put("/api/v1/staff/admissions/{admission_id}/stage", status_code=204)
    def advance_admission(admission_id: UUID, body: admissions.Transition, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"), capability="admissions")
            admissions.advance(connection, admission_id, body)

    @app.get("/api/v1/staff/admissions/{admission_id}/documents")
    def admission_documents(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            return admissions.documents(connection, admission_id)

    @app.put("/api/v1/staff/admissions/{admission_id}/documents/{document_id}", status_code=204)
    async def upload_admission_document(admission_id: UUID, document_id: UUID,
                                        kind: Literal["identity", "prior_marksheet"],
                                        request: Request, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        _, data = await assignments.read_input(request)
        if data is None:
            raise HTTPException(422, "Upload a PDF file.")
        assignments.validate_attachment("admission-document.pdf", data)

        def save():
            with engine.begin() as connection:
                active_staff(connection, credentials, ("admissions",), capability="admissions")
                admissions.add_document(connection, admission_id, document_id, kind, data)

        await run_in_threadpool(save)

    @app.get("/api/v1/staff/admissions/{admission_id}/documents/{document_id}")
    def read_admission_document(admission_id: UUID, document_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions", "management"))
            document = admissions.file(connection, admission_id, document_id)
            connection.execute(text("SELECT portal.audit_admissions_download(:id,:document,'application_document')"),
                               {"id": admission_id, "document": document_id})
            return private_pdf(document, f"admission-document-{document_id}.pdf")

    @app.put("/api/v1/staff/admissions/{admission_id}/documents/{document_id}/review", status_code=204)
    def review_admission_document(admission_id: UUID, document_id: UUID,
                                  body: admissions.DocumentReview, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            admissions.review_document(connection, admission_id, document_id, body.state)

    @app.put("/api/v1/staff/admissions/{admission_id}/offer", response_model=admissions.TokenGrant)
    def prepare_offer(admission_id: UUID, body: admissions.Offer, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            return admissions.offer(connection, admission_id, body)

    @app.put("/api/v1/staff/admissions/{admission_id}/status-code", response_model=admissions.TokenGrant)
    def grant_admission_status(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            return admissions.grant_status_access(connection, admission_id)

    @app.post("/api/v1/admissions/{admission_id}/status")
    def applicant_status(admission_id: UUID, body: admissions.ApplicantToken, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            rows = staff_operations.rows(connection, "SELECT * FROM portal.view_admission_status(:id,:digest,:demo)",
                {"id": admission_id, "digest": auth.digest(body.token), "demo": demo_enabled})
            if not rows:
                raise HTTPException(404, "Application status unavailable")
            return rows[0]

    @app.post("/api/v1/admissions/{admission_id}/accept", status_code=204)
    def accept_offer(admission_id: UUID, body: admissions.ApplicantToken):
        with engine.begin() as connection:
            admissions.accept_offer(connection, admission_id, body.token)

    @app.put("/api/v1/staff/admissions/{admission_id}/transfers/{payment_id}", status_code=204)
    async def record_admission_transfer(admission_id: UUID, payment_id: UUID,
                                        request: Request, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        _, data = await assignments.read_input(request)
        if data is None:
            raise HTTPException(422, "Upload a PDF file.")
        assignments.validate_attachment("transfer-proof.pdf", data)

        def save():
            with engine.begin() as connection:
                active_staff(connection, credentials, ("finance",), capability="admissions")
                admissions.add_transfer(connection, admission_id, payment_id, data)

        await run_in_threadpool(save)

    @app.put("/api/v1/staff/admissions/{admission_id}/enrollment", response_model=admissions.TokenGrant)
    def enroll_admission(admission_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("admissions",), capability="admissions")
            return admissions.enroll(connection, admission_id)

    @app.post("/api/v1/admissions/{admission_id}/claim", status_code=204)
    def claim_admission(admission_id: UUID, body: admissions.Claim):
        with engine.begin() as connection:
            admissions.claim(connection, admission_id, body)

    @app.put("/api/v1/staff/admission-programs/{program_id}/offerings/{offering_id}", status_code=204)
    def configure_admission_offering(program_id: UUID, offering_id: UUID, body: admissions.Offering,
                                     credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",), capability="admissions")
            admissions.set_offering(connection, program_id, offering_id, body.enabled)

    @app.get("/api/v1/staff/teaching-feedback")
    def management_teaching_feedback(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.management_teaching_feedback()")

    @app.get("/api/v1/me/teaching-feedback")
    def student_teaching_feedback(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.student_teaching_feedback()")

    @app.put("/api/v1/me/teaching-feedback/{offering_id}", status_code=204)
    def submit_teaching_feedback(offering_id: UUID, body: staff_workflows.TeachingRating, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            staff_operations.run(connection, "SELECT portal.submit_teaching_feedback(:id,:rating)",
                                 {"id": offering_id, "rating": body.rating})

    @app.get("/api/v1/staff/faculty-surveys")
    def management_faculty_surveys(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.management_faculty_surveys()")

    @app.get("/api/v1/me/faculty-surveys")
    def student_faculty_surveys(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.student_faculty_surveys()")

    @app.put("/api/v1/me/faculty-surveys/{offering_id}/{faculty_id}", status_code=204)
    def submit_faculty_survey(offering_id: UUID, faculty_id: UUID, body: staff_workflows.TeachingRating,
                              credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            staff_operations.run(connection, "SELECT portal.submit_faculty_survey(:offering,:faculty,:rating)",
                                 {"offering": offering_id, "faculty": faculty_id, "rating": body.rating})

    @app.get("/api/v1/staff/faculty-templates")
    def management_faculty_templates(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.management_faculty_templates()")

    @app.post("/api/v1/staff/faculty-templates", status_code=204)
    def publish_faculty_template(body: staff_workflows.FacultyTemplate, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="management_feedback")
            staff_operations.run(connection, """
                SELECT portal.publish_faculty_template(:id,:offering,:instructor,:heading,:prompts,:closes)
            """, body.model_dump())

    @app.get("/api/v1/me/faculty-templates")
    def student_faculty_templates(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.student_faculty_templates()")

    @app.put("/api/v1/me/faculty-templates/{template_id}", status_code=204)
    def answer_faculty_template(template_id: UUID, body: staff_workflows.FacultyTemplateAnswers, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            staff_operations.run(connection, "SELECT portal.submit_faculty_template(:id,:scores)",
                                 {"id": template_id, "scores": body.scores})

    @app.get("/api/v1/staff/tasks")
    def staff_tasks(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_tasks()")

    @app.get("/api/v1/staff/tasks/assignees")
    def staff_task_assignees(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_task_assignees()")

    @app.post("/api/v1/staff/tasks", status_code=204)
    def assign_staff_task(body: staff_workflows.StaffTask, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="management_tasks")
            staff_operations.run(connection, "SELECT portal.assign_staff_task(:id,:recipient,:subject,:body,:deadline)",
                                 body.model_dump())

    @app.put("/api/v1/staff/tasks/{task_id}/complete", status_code=204)
    def complete_staff_task(task_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials)
            staff_operations.run(connection, "SELECT portal.complete_staff_task(:id)", {"id": task_id})

    @app.get("/api/v1/staff/action-policy")
    def staff_action_settings(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_action_requests()")

    @app.get("/api/v1/staff/action-policy/catalog")
    def staff_action_catalog(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
        return [{"id": key, "label": label, "roles": roles}
                for key, (label, roles) in staff_action_policy.CATALOG.items()]

    @app.post("/api/v1/staff/action-policy", status_code=204)
    def request_staff_action(body: staff_action_policy.PolicyRequest, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            if not connection.scalar(text("SELECT portal.request_staff_action(:id,:role,:capability,:blocked,:reason)"),
                                     body.model_dump()):
                raise HTTPException(409, "A request already exists for this action and role")

    @app.put("/api/v1/staff/action-policy/{policy_id}/decision", status_code=204)
    def decide_staff_action(policy_id: UUID, body: staff_action_policy.PolicyDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            if not connection.scalar(text("SELECT portal.decide_staff_action(:id,:approve,:note)"),
                                     {"id": policy_id, **body.model_dump()}):
                raise HTTPException(409, "An independent Management reviewer must decide a pending request")

    @app.get("/api/v1/staff/privileged-roles")
    def privileged_role_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.privileged_role_queue()")

    @app.post("/api/v1/staff/privileged-roles", status_code=204)
    def request_privileged_role(body: staff_accounts.PrivilegedRoleRequest, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin",))
            staff_operations.run(connection,
                "SELECT portal.request_privileged_role(:id,:target,:role_code,:enable,:explanation)", body.model_dump())

    @app.put("/api/v1/staff/privileged-roles/{request_id}/decision", status_code=204)
    def decide_privileged_role(request_id: UUID, body: staff_accounts.PrivilegedRoleDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            staff_operations.run(connection, "SELECT portal.decide_privileged_role(:id,:approve,:explanation)",
                                 {"id": request_id, **body.model_dump()})

    @app.get("/api/v1/staff/accounts")
    def staff_directory(credentials: Bearer, response: Response,
                        q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
                        role: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
                        status: Literal["active", "invited", "awaiting_activation", "inactive"] | None = None,
                        department: UUID | None = None,
                        offset: Annotated[int, Query(ge=0)] = 0,
                        limit: Annotated[int, Query(ge=1, le=200)] = 200):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin",))
            rows = staff_operations.rows(connection, """
                SELECT * FROM portal.search_staff_directory(:query,:role,:status,:department,:size,:offset)
            """, {"query": q, "role": role, "status": status, "department": department,
                   "size": limit + 1, "offset": offset})
        response.headers["X-Has-More"] = str(len(rows) > limit).lower()
        return rows[:limit]

    @app.put("/api/v1/staff/invitations", response_model=staff_accounts.StaffInvitationGrant)
    def staff_invite(body: staff_accounts.Invitation, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin",), capability="staff_invitation")
            grant = staff_accounts.invite(connection, body)
        return grant.model_copy(update={"emailed": staff_accounts.deliver_invitation(grant, body.email, demo_enabled)})

    @app.post("/api/v1/staff-invitations/{invitation_id}/claim", status_code=204)
    def claim_staff_invite(invitation_id: UUID, body: admissions.Claim):
        with engine.begin() as connection:
            staff_accounts.claim(connection, invitation_id, body)

    @app.put("/api/v1/staff/accounts/{user_id}/status", status_code=204)
    def staff_account_status(user_id: UUID, body: staff_accounts.AccountStatus, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin",), capability="staff_accounts")
            staff_accounts.set_status(connection, user_id, body.enabled)

    @app.put("/api/v1/staff/accounts/{user_id}/roles", status_code=204)
    def staff_account_role(user_id: UUID, body: staff_accounts.RoleStatus, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("user_admin",), capability="staff_accounts")
            staff_accounts.set_role(connection, user_id, body)

    @app.get("/api/v1/staff/hr/employees")
    def hr_employees(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",))
            return staff_operations.rows(connection, "SELECT * FROM portal.hr_staff_directory()")

    @app.get("/api/v1/staff/hod/department-students")
    def hod_department_students(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hod",))
            return staff_operations.rows(connection, "SELECT * FROM portal.hod_department_roster()")

    @app.get("/api/v1/staff/management/hod-leave")
    def hod_leave_delegations(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.hod_leave_departments()")

    @app.put("/api/v1/staff/management/hod-leave/{department}", status_code=204)
    def change_hod_leave_delegation(department: UUID, body: staff_accounts.AccountStatus, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="approval_decisions")
            staff_operations.run(connection, "SELECT portal.set_hod_leave_delegation(:department,:enabled)",
                                 {"department": department, "enabled": body.enabled})

    @app.get("/api/v1/staff/hr/leave")
    def hr_leave(credentials: Bearer, response: Response, for_review: bool = False):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr", "hod") if for_review else ())
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_leave_list(:review)",
                                         {"review": for_review})

    @app.get("/api/v1/staff/hr/leave-calendar/{year}")
    def leave_calendar(year: Annotated[int, ApiPath(ge=2000,le=2100)], credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_leave_calendar(:year)", {"year": year})[0]

    @app.put("/api/v1/staff/hr/leave-calendar/{year}", status_code=204)
    def save_leave_calendar(year: Annotated[int, ApiPath(ge=2000,le=2100)], body: staff_operations.LeaveCalendar,
                            credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",), capability="staff_leave")
            staff_operations.run(connection, "SELECT portal.set_staff_leave_calendar(:year,:days,:holidays)",
                                 {"year": year, "days": sorted(body.weekdays), "holidays": sorted(body.holidays)})

    @app.put("/api/v1/staff/hr/leave-carryover/{year}", status_code=204)
    def save_leave_carryover(year: Annotated[int, ApiPath(ge=2000,le=2100)], body: staff_operations.LeaveCarryover,
                             credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",), capability="staff_leave")
            staff_operations.run(connection, "SELECT portal.set_leave_carryover(:year,:maximum,:expiry)",
                                 {"year": year, **body.model_dump()})

    @app.get("/api/v1/staff/hr/leave-balances")
    def staff_leave_balances(year: Annotated[int, Query(ge=2000,le=2100)], credentials: Bearer,
                             response: Response, employee: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",) if employee else ())
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_leave_balances(:employee,:year)",
                                         {"employee": employee, "year": year})

    @app.post("/api/v1/staff/hr/leave-balances", status_code=204)
    def adjust_staff_leave_balance(body: staff_operations.LeaveBalanceAdjustment, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",), capability="staff_leave")
            staff_operations.run(connection, """
                SELECT portal.adjust_staff_leave_balance(:id,:employee,:year_no,:category,:change_days,:explanation)
            """, body.model_dump())

    @app.post("/api/v1/staff/hr/leave", status_code=204)
    def submit_staff_leave(body: staff_operations.StaffLeaveApplication, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials)
            staff_operations.run(connection, "SELECT portal.submit_staff_leave(:id,:start_on,:end_on,:kind,:reason)",
                                 body.model_dump())

    @app.put("/api/v1/staff/hr/leave/{leave_id}/decision", status_code=204)
    def decide_staff_leave(leave_id: UUID, body: staff_operations.StaffLeaveDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, () if body.outcome == "withdrawn" else ("hr", "hod"),
                         capability=None if body.outcome == "withdrawn" else "staff_leave")
            staff_operations.run(connection, "SELECT portal.decide_staff_leave(:id,:outcome,:reason)",
                                 {"id": leave_id, **body.model_dump()})

    @app.get("/api/v1/staff/hr/payroll")
    def payroll_inputs(period: date, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr", "management"))
            return staff_operations.payroll(connection, period)

    @app.get("/api/v1/staff/hr/payroll/export")
    def payroll_export(period: date, credentials: Bearer):
        if period.day != 1:
            raise HTTPException(422, "Choose the first day of the payroll month")
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr", "management"), capability="report_export")
            rows = staff_operations.rows(connection, "SELECT * FROM portal.approved_payroll_export(:period)",
                                         {"period": period})
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("period", "input_id", "employee_id", "employee", "kind", "amount_paise"))
        writer.writerows((period, row["input_id"], row["employee_id"], management_analytics.csv_label(row["employee"]),
                          row["kind"], row["amount_paise"]) for row in rows)
        return Response(output.getvalue(), media_type="text/csv", headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="approved-payroll-{period:%Y-%m}.csv"',
        })

    @app.post("/api/v1/staff/hr/payroll", status_code=204)
    def create_payroll_input(body: staff_operations.PayrollInputCreate, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hr",), capability="payroll")
            staff_operations.run(connection, """
                SELECT portal.create_payroll_input(:id,:employee_id,:period,:kind,:amount_paise,:note,:leave_id)
            """, body.model_dump())

    @app.put("/api/v1/staff/hr/payroll/{input_id}/decision", status_code=204)
    def review_payroll_input(input_id: UUID, body: staff_operations.PayrollInputReview, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="payroll")
            staff_operations.run(connection, "SELECT portal.review_payroll_input(:id,:outcome,:reason)",
                                 {"id": input_id, **body.model_dump()})

    @app.get("/api/v1/staff/logistics/resources")
    def logistics_resources(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.logistics_resources()")

    @app.put("/api/v1/staff/logistics/resources/{resource_id}", status_code=204)
    def save_logistics_resource(resource_id: UUID, body: staff_operations.LogisticsResource, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport",), capability="logistics")
            staff_operations.run(connection, """
                SELECT portal.save_logistics_resource(:id,:kind,:code,:title,:stops,:capacity,:fee_paise,:active)
            """, {"id": resource_id, **body.model_dump()})

    @app.get("/api/v1/staff/logistics/resources/{resource_id}/fee-rule")
    def logistics_fee_rule(resource_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "hostel_transport"))
            rows = staff_operations.rows(connection, "SELECT * FROM portal.logistics_fee_rule(:id)", {"id": resource_id})
            if not rows:
                raise HTTPException(404, "Logistics resource unavailable")
            return rows[0]

    @app.put("/api/v1/staff/logistics/resources/{resource_id}/fee-rule", status_code=204)
    def save_logistics_fee_rule(resource_id: UUID, body: staff_operations.LogisticsFeeRule, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="logistics")
            staff_operations.run(connection, "SELECT portal.set_logistics_fee_rule(:id,:mode,:fee_paise,:due_offset)",
                                 {"id": resource_id, **body.model_dump()})

    @app.get("/api/v1/staff/logistics/resources/{resource_id}/stop-prices")
    def transport_stop_prices(resource_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "hostel_transport"))
            return staff_operations.rows(connection, "SELECT * FROM portal.transport_stop_prices_for(:id)",
                                         {"id": resource_id})

    @app.put("/api/v1/staff/logistics/resources/{resource_id}/stop-prices", status_code=204)
    def save_transport_stop_price(resource_id: UUID, body: staff_operations.TransportStopPrice, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="logistics")
            staff_operations.run(connection, "SELECT portal.set_transport_stop_price(:id,:stop,:fee_paise)",
                                 {"id": resource_id, **body.model_dump()})

    @app.get("/api/v1/staff/logistics/students")
    def logistics_students(credentials: Bearer, response: Response,
                           term: Annotated[str, Query(min_length=1, max_length=180)]):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport",))
            return staff_operations.rows(connection, "SELECT * FROM portal.logistics_students(:term)", {"term": term})

    @app.get("/api/v1/staff/logistics/allocations")
    def logistics_allocations(credentials: Bearer, response: Response, resource_id: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.logistics_allocations(:resource)",
                                         {"resource": resource_id})

    @app.post("/api/v1/staff/logistics/allocations", status_code=204)
    def allocate_logistics(body: staff_operations.LogisticsBooking, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport",), capability="logistics")
            staff_operations.run(connection, """
                SELECT portal.allocate_logistics(:id,:resource_id,:student_id,:start_on,:end_on,:pickup_stop)
            """, body.model_dump())

    @app.put("/api/v1/staff/logistics/allocations/{allocation_id}/release", status_code=204)
    def release_logistics(allocation_id: UUID, body: staff_operations.LogisticsRelease, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("hostel_transport",), capability="logistics")
            staff_operations.run(connection, "SELECT portal.release_logistics(:id,:end_on)",
                                 {"id": allocation_id, "end_on": body.end_on})

    @app.get("/api/v1/me/logistics")
    def my_logistics(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.student_logistics()")

    @app.get("/api/v1/me/academic-calendar")
    def student_academic_calendar(start: date, end: date, credentials: Bearer, response: Response):
        academic_calendar.window(start, end)
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return {"timezone": academic_records.institution_zone(connection).key,
                    "events": staff_operations.rows(connection, "SELECT * FROM portal.calendar_student_events(:start,:end)", {"start": start, "end": end})}

    @app.get("/api/v1/me/academic-calendar/{event_id}")
    def student_calendar_event(event_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            records = staff_operations.rows(connection, "SELECT * FROM portal.calendar_student_events(DATE '1901-01-01',DATE '9997-12-31',:target)", {"target": event_id})
            if not records:
                raise HTTPException(404, "Calendar update unavailable")
            return records[0]

    @app.get("/api/v1/staff/academic/calendar")
    def staff_academic_calendar(start: date, end: date, credentials: Bearer, response: Response):
        academic_calendar.window(start, end)
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            role = active_staff(connection, credentials, ("management", "academic_coordinator"))
            actor = connection.scalar(text("SELECT user_id FROM portal.staff_actor()"))
            allowed = bool(connection.scalar(text("SELECT portal.staff_action_allowed(:capability)"),
                           {"capability": "approval_decisions" if role.code == "management" else "academic_coordination"}))
            events = staff_operations.rows(connection, "SELECT * FROM portal.calendar_staff_events(:start,:end)", {"start": start, "end": end})
            for event in events:
                event["may_edit"] = allowed and event["status"] in ("draft", "rejected")
                event["may_submit"] = allowed and event["status"] == "draft" and event["last_editor"] == actor
                event["may_review"] = allowed and role.code == "management" and event["status"] == "pending" and event["last_editor"] != actor
                event["may_request_cancellation"] = allowed and event["status"] == "published"
                event["may_review_cancellation"] = allowed and role.code == "management" and event["status"] == "cancel_pending" and event["cancel_requester"] != actor
            zone = academic_records.institution_zone(connection)
            return {"events": events, "may_author": allowed, "timezone": zone.key,
                    "current_year": datetime.now(zone).year, "programs": staff_operations.rows(connection, "SELECT * FROM portal.academic_program_structure()")}


    @app.put("/api/v1/staff/academic/calendar/{event_id}", status_code=204)
    def save_academic_calendar(event_id: UUID, body: academic_calendar.Event, credentials: Bearer):
        with engine.begin() as connection:
            role = active_staff(connection, credentials, ("management", "academic_coordinator"))
            require_staff_action(connection, "approval_decisions" if role.code == "management" else "academic_coordination")
            staff_operations.run(connection, """SELECT portal.save_calendar_event(
              :target,:program,:term,:kind,:title,:details,:starts_on,:ends_on)""", {"target": event_id, **body.model_dump()})

    @app.post("/api/v1/staff/academic/calendar/{event_id}/actions", status_code=204)
    def academic_calendar_action(event_id: UUID, body: academic_calendar.Action, credentials: Bearer):
        with engine.begin() as connection:
            review = body.action in ("publish", "reject", "cancel", "reject_cancellation")
            role = active_staff(connection, credentials, ("management",) if review else ("management", "academic_coordinator"))
            require_staff_action(connection, "approval_decisions" if role.code == "management" else "academic_coordination")
            staff_operations.run(connection, "SELECT portal.act_calendar_event(:target,:operation,:note)",
                                 {"target": event_id, "operation": body.action, "note": body.reason})

    @app.get("/api/v1/staff/academic/structure")
    def academic_structure(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            role = active_staff(connection, credentials, ("management", "academic_coordinator"))
            programs = staff_operations.rows(connection, "SELECT * FROM portal.academic_program_structure()")
            departments = staff_operations.rows(connection, "SELECT * FROM portal.academic_departments()")
            return {"programs": programs, "departments": departments}

    @app.put("/api/v1/staff/academic/programs/{program}/department", status_code=204)
    def set_program_department(program: UUID, body: staff_operations.ProgramDepartment, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="approval_decisions")
            staff_operations.run(connection, "SELECT portal.set_program_department(:program,:department)",
                                 {"program": program, "department": body.department})

    @app.get("/api/v1/staff/academic/sections")
    def academic_sections(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "academic_coordinator"))
            return staff_operations.rows(connection, "SELECT * FROM portal.academic_sections()")

    @app.put("/api/v1/staff/academic/sections", status_code=204)
    def save_academic_section(body: staff_operations.AcademicSection, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",), capability="academic_coordination")
            staff_operations.run(connection, "SELECT portal.save_academic_section(:id,:program,:term,:label,:enabled)",
                                 body.model_dump())

    @app.get("/api/v1/staff/academic/sections/{section}/students")
    def academic_section_students(section: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",))
            return staff_operations.rows(connection, "SELECT * FROM portal.academic_section_students(:section)",
                                         {"section": section})

    @app.put("/api/v1/staff/academic/sections/{section}/students/{student}", status_code=204)
    def assign_academic_section(section: UUID, student: UUID, body: staff_accounts.AccountStatus, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",), capability="academic_coordination")
            staff_operations.run(connection, "SELECT portal.assign_academic_section(:section,:student,:enabled)",
                                 {"section": section, "student": student, "enabled": body.enabled})

    @app.get("/api/v1/staff/academic/offerings")
    def coordinator_offerings(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",))
            return staff_operations.rows(connection, "SELECT * FROM portal.coordinator_offerings()")

    @app.get("/api/v1/staff/academic/offerings/{offering_id}/faculty")
    def coordinator_faculty(offering_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",))
            return staff_operations.rows(connection, "SELECT * FROM portal.coordinator_faculty(:offering)",
                                         {"offering": offering_id})

    @app.put("/api/v1/staff/academic/offerings/{offering_id}/faculty/{binding_id}", status_code=204)
    def allocate_faculty(offering_id: UUID, binding_id: UUID,
                         body: staff_operations.FacultyAllocation, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",), capability="academic_coordination")
            staff_operations.run(connection, "SELECT portal.set_faculty_allocation(:offering,:binding,:enabled)",
                                 {"offering": offering_id, "binding": binding_id, "enabled": body.enabled})

    @app.get("/api/v1/staff/academic/offerings/{offering_id}/classes")
    def coordinator_classes(offering_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",))
            return staff_operations.rows(connection, "SELECT * FROM portal.coordinator_classes(:offering)",
                                         {"offering": offering_id})

    @app.put("/api/v1/staff/academic/offerings/{offering_id}/classes/{class_id}", status_code=204)
    def save_coordinator_class(offering_id: UUID, class_id: UUID,
                               body: staff_operations.CoordinatedClass, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("academic_coordinator",), capability="academic_coordination")
            staff_operations.run(connection, """
             SELECT portal.save_coordinator_class(:id,:offering,:title,:starts_at,:ends_at,:classroom,
                                                  :instructor_binding_id,:live_url,:status,:published)
            """, {"id": class_id, "offering": offering_id, **body.model_dump()})

    @app.get("/api/v1/auth/setup")
    def account_setup_status(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            who = authenticated(connection, credentials, allow_setup=True)
            return {"must_change_password": account_setup.needs_setup(connection, who.user_id)}

    @app.post("/api/v1/staff/auth/recovery", status_code=202)
    def begin_staff_recovery(body: account_setup.RecoveryRequest, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        manual_staging = (
            limited_launch and os.getenv("PORTAL_ENV") == "local-staging"
            and request.client is not None and request.client.host in {"127.0.0.1", "::1"}
            and bool(os.getenv("PORTAL_STAGING_RECOVERY_DIRECTORY"))
        )
        return {"challenge": account_setup.begin(
            engine, body, secret, demo_enabled, staff=True, manual_staging=manual_staging,
        )}

    @app.post("/api/v1/staff/auth/recovery/reset", status_code=204)
    def complete_staff_recovery(body: account_setup.RecoveryReset):
        account_setup.reset(engine, body, secret, staff=True)

    @app.post("/api/v1/auth/recovery", status_code=202)
    def begin_recovery(body: account_setup.RecoveryRequest, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"challenge": account_setup.begin(engine, body, secret, demo_enabled)}

    @app.post("/api/v1/auth/recovery/reset", status_code=204)
    def complete_recovery(body: account_setup.RecoveryReset):
        account_setup.reset(engine, body, secret)

    @app.put("/api/v1/auth/password", status_code=204)
    def change_password(body: account_setup.PasswordChange, credentials: Bearer):
        with engine.begin() as connection:
            who = authenticated(connection, credentials, allow_setup=True)
            account_setup.change(connection, who.user_id, body)

    @app.get("/api/v1/me/profile", response_model=students.StudentProfile)
    def profile(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            return students.read_profile(connection, identity.institution, identity.user_id)

    @app.patch("/api/v1/me/profile", response_model=students.StudentProfile)
    def update_profile(body: students.ProfileUpdate, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            return students.update_profile(connection, identity.institution, identity.user_id, body)

    @app.get("/api/v1/me/dashboard", response_model=Dashboard)
    def dashboard(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            return Dashboard(
                student=students.read_profile(connection, identity.institution, identity.user_id),
                courses=learning.courses(connection),
                attendance=academic_records.attendance(connection),
                today=academic_records.today_timetable(connection),
                upcoming_assignments=assignments.upcoming(connection),
                upcoming_quizzes=[quiz for quiz in quizzes.list_quizzes(connection)
                                  if quiz.active_attempt or (quiz.can_start and quiz.score is None)][:5],
                unread_notifications=notifications.unread_count(connection),
                upcoming_exams=exams_results.exams(connection, 3, 0, upcoming=True),
                recent_results=exams_results.results(connection, 3, 0),
                support_requests=support.list_tickets(connection, identity.user_id, limit=3),
                announcements=student_services.announcements(connection, limit=3),
                fees_due_paise=fees.summary(connection)["outstanding_paise"],
            )

    @app.get("/api/v1/me/ui-bootstrap")
    def student_ui_bootstrap(anchor: date, credentials: Bearer, response: Response):
        if not 1901 <= anchor.year <= 9997:
            raise HTTPException(422, "Choose a supported dashboard date")
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            courses = learning.courses(connection)
            data = {
                "/me/courses": courses,
                "/me/notifications": notifications.inbox(connection, 25, 0),
                "/me/assignments": assignments.list_assignments(connection),
                "/me/attendance/history": academic_records.attendance_history(connection, 50, 0),
                "/me/attendance": academic_records.attendance(connection),
                "/me/announcements": student_services.announcements(connection),
                "/me/fees": {**fees.overview(connection), "sandbox_available": demo_enabled},
                "/me/library": student_campus.library(connection, ""),
                "/me/leave-requests": leave_requests.list_requests(connection, 25, 0),
                "/me/career": student_campus.career(connection),
                "/me/results": exams_results.results(connection, 25, 0),
                "/me/chat": student_campus.chat(connection),
                "/me/alumni": student_campus.alumni(connection),
            }
            for offset in (0, 31, 62, 93):
                start = anchor + timedelta(days=-56+offset)
                end = anchor + timedelta(days=min(56,-56+offset+30))
                data[f"/me/timetable?start={start}&end={end}"] = academic_records.timetable(connection, start, end)
            for course in courses:
                data[f"/me/courses/{course.id}"] = learning.course(connection, course.id)
            return data

    @app.get("/api/v1/me/courses", response_model=list[learning.CourseSummary])
    def courses(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return learning.courses(connection)

    @app.get("/api/v1/me/courses/{offering_id}/grades")
    def course_grades(offering_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            learning.require_course(connection, offering_id)
            coursework = assignments.list_assignments(connection, offering_id=offering_id)
            return {
                "assignments": [{"id": item.id, "title": item.title, "status": item.status,
                                 "score": item.score, "maximum_marks": item.maximum_marks,
                                 "feedback": item.feedback} for item in coursework],
                "quizzes": quizzes.list_quizzes(connection, offering_id=offering_id),
            }

    @app.get("/api/v1/me/courses/{offering_id}", response_model=learning.CourseDetail)
    def course(offering_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return learning.course(connection, offering_id)

    lesson_path = "/api/v1/me/courses/{offering_id}/lessons/{lesson_id}"

    @app.get(lesson_path, response_model=learning.LessonDetail)
    def lesson(offering_id: UUID, lesson_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return learning.lesson(connection, offering_id, lesson_id)

    @app.put(lesson_path + "/completion", response_model=learning.LessonDetail)
    def complete_lesson(offering_id: UUID, lesson_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return learning.complete(connection, offering_id, lesson_id)

    @app.get(lesson_path + "/materials/{material_id}")
    def download(offering_id: UUID, lesson_id: UUID, material_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            row = learning.material(connection, offering_id, lesson_id, material_id)
            return PlainTextResponse(row.content, headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{row.filename}"',
                "X-Content-Type-Options": "nosniff",
            })

    assignment_path = "/api/v1/me/assignments"

    @app.get(assignment_path, response_model=list[assignments.Assignment])
    def list_assignments(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return assignments.list_assignments(connection)

    @app.get(assignment_path + "/{assignment_id}", response_model=assignments.AssignmentDetail)
    def assignment_detail(assignment_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return assignments.detail(connection, assignment_id)

    @app.put(
        assignment_path + "/{assignment_id}/submission",
        response_model=assignments.Receipt,
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/pdf": {"schema": {"type": "string", "format": "binary"}},
        }}},
    )
    async def submit_assignment(
        assignment_id: UUID, request: Request, response: Response, credentials: Bearer,
        filename: Annotated[str, Query(min_length=5, max_length=180)],
    ):
        if credentials is None:
            raise auth.unauthorized()
        data = await assignments.read_upload(request, filename)

        def save():
            with engine.begin() as connection:
                identity = authenticated(connection, credentials)
                receipt = assignments.submit(connection, assignment_id, identity.user_id, filename, data)
                notifications.record(connection, identity.institution, identity.user_id, receipt.receipt_id,
                                     assignment_id=assignment_id)
                return receipt

        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(save)

    @app.get(assignment_path + "/{assignment_id}/receipts/{receipt_id}/file")
    def student_submission_download(assignment_id: UUID, receipt_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            entry = assignments.student_file(connection, assignment_id, receipt_id)
        extension = entry["filename"].rpartition(".")[2].lower()
        return Response(entry["file_data"], media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="submission-{receipt_id}.{extension}"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        })

    @app.put(assignment_path + "/{assignment_id}/draft", response_model=assignments.Draft)
    async def save_assignment_draft(assignment_id: UUID, request: Request, response: Response, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        body, data = await assignments.read_input(request)

        def save():
            with engine.begin() as connection:
                identity = authenticated(connection, credentials)
                return assignments.save_draft(connection, assignment_id, identity.user_id, body, data)

        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(save)

    @app.post(assignment_path + "/{assignment_id}/submission", response_model=assignments.Receipt)
    async def submit_assignment_with_comment(assignment_id: UUID, request: Request, response: Response, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        body, data = await assignments.read_input(request)
        filename = body.attachment.filename if body.attachment else None

        def save():
            with engine.begin() as connection:
                identity = authenticated(connection, credentials)
                receipt = assignments.submit(connection, assignment_id, identity.user_id, filename, data, body.comment)
                notifications.record(connection, identity.institution, identity.user_id, receipt.receipt_id,
                                     assignment_id=assignment_id)
                return receipt

        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(save)

    review_path = "/api/v1/staff/assignment-reviews"

    @app.get(review_path)
    def assignment_review_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            teaching_access(connection, credentials)
            return assignments.review_queue(connection)

    @app.get(review_path + "/{receipt_id}/file", response_class=Response)
    def assignment_review_file(receipt_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials)
            entry = assignments.review_file(connection, receipt_id)
            connection.execute(text("SELECT portal.audit_staff_submission_download(:id)"), {"id": receipt_id})
        extension = entry.filename.rpartition(".")[2].lower()
        return Response(entry.file_data, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="submission-{receipt_id}.{extension}"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        })

    @app.post(review_path + "/{receipt_id}", status_code=204)
    def record_assignment_review(receipt_id: UUID, body: assignments.ReviewInput, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assignments.record_review(connection, receipt_id, body)

    @app.get("/api/v1/staff/assessments")
    def assessment_authoring_workspace(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            teaching_access(connection, credentials)
            view = assessment_authoring.workspace(connection)
            if not view["courses"]:
                raise HTTPException(403, "An assigned course is required")
            return view

    @app.put("/api/v1/staff/quizzes/{quiz_id}", status_code=204)
    def save_quiz(quiz_id: UUID, body: assessment_authoring.QuizDraft, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assessment_authoring.save_quiz(connection, quiz_id, body)

    @app.put("/api/v1/staff/quizzes/{quiz_id}/publish", status_code=204)
    def publish_quiz(quiz_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assessment_authoring.publish_quiz(connection, quiz_id)

    @app.put("/api/v1/staff/assignments/{assignment_id}/draft", status_code=204)
    def save_assignment(assignment_id: UUID, body: assessment_authoring.AssignmentDraft, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assessment_authoring.assignment_command(connection, assignment_id, body)

    @app.put("/api/v1/staff/assignments/{assignment_id}/publish", status_code=204)
    def publish_assignment(assignment_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assessment_authoring.assignment_command(connection, assignment_id)

    @app.put("/api/v1/staff/assignments/{assignment_id}/policy", status_code=204)
    def update_assignment_policy(assignment_id: UUID, body: assessment_authoring.AssignmentPolicy, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_assessments")
            assessment_authoring.set_policy(connection, assignment_id, body)

    @app.get("/api/v1/me/quizzes", response_model=list[quizzes.Quiz])
    def student_quizzes(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return quizzes.list_quizzes(connection)

    @app.post("/api/v1/me/quizzes/{quiz_id}/attempts", response_model=quizzes.QuizAttempt)
    def start_quiz_attempt(quiz_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return quizzes.start(connection, quiz_id)

    @app.get("/api/v1/me/quiz-attempts/{attempt_id}", response_model=quizzes.QuizAttempt)
    def read_quiz_attempt(attempt_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return quizzes.attempt_detail(connection, attempt_id)

    @app.put("/api/v1/me/quiz-attempts/{attempt_id}", response_model=quizzes.QuizAttempt)
    def submit_quiz_attempt(attempt_id: UUID, body: quizzes.QuizAnswers, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return quizzes.finish(connection, attempt_id, body)

    @app.get("/api/v1/me/timetable", response_model=academic_records.Timetable)
    def timetable(start: date, end: date, credentials: Bearer, response: Response):
        academic_records.date_window(start, end)
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return academic_records.timetable(connection, start, end)

    @app.get("/api/v1/me/timetable/export", response_class=Response, responses={
        200: {"content": {"text/csv": {}, "text/calendar": {}}},
    })
    def export_timetable(start: date, end: date, credentials: Bearer, format: Literal["csv", "ics"] = "csv"):
        academic_records.date_window(start, end)
        with engine.begin() as connection:
            authenticated(connection, credentials)
            schedule = academic_records.timetable(connection, start, end)
        if format == "ics":
            data, media_type = academic_records.timetable_icalendar(schedule), "text/calendar"
        else:
            data, media_type = academic_records.timetable_csv(schedule), "text/csv"
        return Response(data, media_type=media_type, headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="timetable.{format}"',
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/v1/me/timetable/{session_id}", response_model=academic_records.ClassSession)
    def class_detail(session_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return academic_records.class_detail(connection, session_id)

    @app.get("/api/v1/me/attendance", response_model=academic_records.AttendanceSummary)
    def attendance(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return academic_records.attendance(connection)

    @app.get("/api/v1/me/attendance/history", response_model=list[academic_records.AttendanceEntry])
    def attendance_history(
        credentials: Bearer, response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
        session_id: UUID | None = None,
    ):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return academic_records.attendance_history(connection, limit, offset, session_id)

    @app.get("/api/v1/me/leave-requests", response_model=list[leave_requests.LeaveRequest])
    def list_leave_requests(
        credentials: Bearer, response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return leave_requests.list_requests(connection, limit, offset)

    @app.get("/api/v1/me/leave-requests/{request_id}", response_model=leave_requests.LeaveRequest)
    def leave_request_detail(request_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return leave_requests.detail(connection, request_id)

    @app.post("/api/v1/me/leave-requests", response_model=leave_requests.LeaveRequest, status_code=201,
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {}}}})
    async def submit_leave_request(request: Request, credentials: Bearer, response: Response):
        if credentials is None:
            raise auth.unauthorized()
        submission, proof = await leave_requests.read_submission(request)

        def save():
            with engine.begin() as connection:
                identity = authenticated(connection, credentials)
                saved = leave_requests.submit(connection, identity.institution, identity.user_id, submission, proof)
                notifications.record(connection, identity.institution, identity.user_id, saved.id, leave_request_id=saved.id)
                return saved

        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(save)

    @app.get("/api/v1/me/notifications", response_model=list[notifications.Notification])
    def student_notifications(
        credentials: Bearer, response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return notifications.inbox(connection, limit, offset)

    @app.put("/api/v1/me/notifications/read-all", status_code=204)
    def read_all_notifications(credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            notifications.mark_all_read(connection)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    @app.put("/api/v1/me/notifications/{notification_id}/read", status_code=204)
    def read_notification(notification_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            notifications.mark_read(connection, notification_id)
        return Response(status_code=204, headers={"Cache-Control": "no-store"})

    def service_access(connection: Connection, credentials: Bearer, permission: str) -> None:
        authenticated(connection, credentials)
        if permission not in student_services.permissions(connection):
            raise HTTPException(403, "Staff permission required")

    @app.get("/api/v1/me/registration")
    def own_registration(credentials:Bearer,response:Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            authenticated(connection,credentials)
            return {"windows":staff_operations.rows(connection,"SELECT * FROM portal.registration_windows ORDER BY closes_at DESC LIMIT 100"),
                "options":staff_operations.rows(connection,"SELECT * FROM portal.student_registration_options() LIMIT 500"),
                "requests":staff_operations.rows(connection,"SELECT * FROM portal.registration_requests ORDER BY submitted_at DESC LIMIT 200"),
                "enrollments":staff_operations.rows(connection,"SELECT offering_id FROM portal.current_enrollments"),
                "terms":staff_operations.rows(connection,"SELECT * FROM portal.student_term_enrollments")}

    @app.post("/api/v1/me/registration",status_code=204)
    def student_registration_request(body:student_registration.Request,credentials:Bearer):
        with engine.begin() as connection:
            authenticated(connection,credentials)
            staff_operations.run(connection,"SELECT portal.submit_registration(:id,:window_id,:kind,:offering_id,:reason)",body.model_dump())

    @app.get("/api/v1/staff/registration/configuration")
    def registration_configuration(credentials:Bearer,response:Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            active_staff(connection,credentials,("hod","academic_coordinator"))
            return connection.scalar(text("SELECT portal.registration_configuration()"))

    @app.post("/api/v1/staff/registration/windows",status_code=204)
    def create_registration_window(body:student_registration.Window,credentials:Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("hod","academic_coordinator"))
            values=body.model_dump();values["options"]=json.dumps([o.model_dump(mode="json") for o in body.options])
            staff_operations.run(connection,"""SELECT portal.publish_registration_window(:id,:program_id,:semester_id,:semester_number,
                :opens_at,:closes_at,CAST(:options AS jsonb))""",values)

    @app.get("/api/v1/staff/registration")
    def student_registration_queue(credentials:Bearer,response:Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            active_staff(connection,credentials,("hod","academic_coordinator"))
            return staff_operations.rows(connection,"SELECT * FROM portal.registration_queue()")

    @app.put("/api/v1/staff/registration/{target}/decision",status_code=204)
    def student_registration_decision(target:UUID,body:student_registration.Review,credentials:Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("hod","academic_coordinator"))
            staff_operations.run(connection,"SELECT portal.review_registration(:target,:approve,:reason)",{"target":target,**body.model_dump()})

    @app.get("/api/v1/me/alumni-community")
    def student_alumni_community(credentials: Bearer,response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            identity=authenticated(connection,credentials)
            return {"user_id":identity.user_id,"profiles":staff_operations.rows(connection,"SELECT * FROM portal.alumni_profiles ORDER BY user_id LIMIT 200"),
                "posts":staff_operations.rows(connection,"SELECT * FROM portal.alumni_posts ORDER BY created_at DESC LIMIT 200")}

    @app.put("/api/v1/me/alumni-community/profile",status_code=204)
    def save_student_alumni_profile(body: alumni_community.Profile,credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection,credentials)
            staff_operations.run(connection,"SELECT portal.save_alumni_profile(:headline,:bio,:career,:visible)",body.model_dump())

    @app.post("/api/v1/me/alumni-community/posts",status_code=204)
    def submit_student_alumni_post(body: alumni_community.Post,credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection,credentials)
            staff_operations.run(connection,"SELECT portal.submit_alumni_post(:id,:kind,:body)",body.model_dump())

    @app.get("/api/v1/staff/alumni-community")
    def staff_alumni_community(credentials: Bearer,response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            active_staff(connection,credentials,("management","user_admin"))
            return connection.scalar(text("SELECT portal.alumni_review_queue()"))

    @app.put("/api/v1/staff/alumni-community/{target}/decision",status_code=204)
    def review_student_alumni_record(target:UUID,body:alumni_community.Review,credentials:Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("management","user_admin"))
            staff_operations.run(connection,"SELECT portal.review_alumni_record(:target,:profile,:approve,:reason)",{"target":target,**body.model_dump()})

    @app.get("/api/v1/me/scholarships")
    def student_scholarships(credentials: Bearer,response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            authenticated(connection,credentials)
            return {"schemes":staff_operations.rows(connection,"SELECT * FROM portal.scholarship_schemes ORDER BY closes_at,id LIMIT 200"),
                "applications":staff_operations.rows(connection,"SELECT * FROM portal.scholarship_applications ORDER BY submitted_at DESC LIMIT 200"),
                "outcomes":staff_operations.rows(connection,"SELECT * FROM portal.own_scholarship_outcomes()"),
                "documents":student_documents.listing(connection),"invoices":staff_operations.rows(connection,"SELECT id,reference FROM portal.fee_invoices ORDER BY due_on LIMIT 200")}

    @app.post("/api/v1/me/scholarships",status_code=204)
    def apply_student_scholarship(body: scholarships.Application,credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection,credentials)
            staff_operations.run(connection,"SELECT portal.apply_scholarship(:id,:scheme_id,:invoice_id,:document_id,:statement)",body.model_dump())

    @app.post("/api/v1/staff/scholarships",status_code=204)
    def publish_scholarship_scheme(body: scholarships.Scheme,credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("finance",),capability="finance")
            staff_operations.run(connection,"SELECT portal.publish_scholarship(:id,:title,:requirements,:amount_paise,:closes_at)",body.model_dump())

    @app.get("/api/v1/staff/scholarships")
    def scholarship_review_queue(credentials: Bearer,response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            active_staff(connection,credentials,("finance",))
            return staff_operations.rows(connection,"SELECT * FROM portal.scholarship_queue()")

    @app.put("/api/v1/staff/scholarships/{target}/decision",status_code=204)
    def review_student_scholarship(target: UUID,body: scholarships.Review,credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("finance",),capability="finance")
            staff_operations.run(connection,"SELECT portal.review_scholarship(:target,:propose,:reason)",{"target":target,**body.model_dump()})

    @app.get("/api/v1/me/mentor-appointments")
    def own_mentor_appointments(credentials: Bearer, response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            authenticated(connection,credentials)
            return {"slots":list(connection.scalars(text("SELECT * FROM portal.available_mentor_slots()"))),
                "bookings":staff_operations.rows(connection,"SELECT * FROM portal.mentor_bookings ORDER BY created_at DESC LIMIT 200")}

    @app.post("/api/v1/me/mentor-appointments",status_code=204)
    def change_own_appointment(body: mentor_appointments.Booking, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection,credentials)
            mentor_appointments.change(connection,body)

    @app.get("/api/v1/staff/mentor-appointments")
    def assigned_appointments(credentials: Bearer,response: Response):
        response.headers["Cache-Control"]="no-store"
        with engine.begin() as connection:
            active_staff(connection,credentials,("mentor",))
            return staff_operations.rows(connection,"SELECT * FROM portal.mentor_booking_queue()")

    @app.post("/api/v1/staff/mentor-appointments",status_code=204)
    def publish_appointment_slot(body: mentor_appointments.Slot, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection,credentials,("mentor",),capability="mentoring")
            staff_operations.run(connection,"SELECT portal.publish_mentor_slot(:id,:starts_at,:ends_at,:location)",body.model_dump())

    @app.get("/api/v1/me/activities")
    def student_activities(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return campus_activities.overview(connection)

    @app.put("/api/v1/me/activities/{target}/{operation}", status_code=204)
    def student_activity_change(target: UUID, operation: Literal["join","cancel"], credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            campus_activities.change(connection,target,operation=="cancel")

    @app.get("/api/v1/me/activities/{target}/certificate")
    def participation_certificate(target: UUID, credentials: Bearer):
        from app.core.pdf import text_pdf
        with engine.begin() as connection:
            authenticated(connection, credentials)
            record=connection.execute(text("""SELECT certificate_id,certificate_name,certificate_title,issued_at
              FROM portal.campus_participations WHERE id=:id AND status='attended' AND certificate_id IS NOT NULL"""),{"id":target}).one_or_none()
            if record is None:raise HTTPException(404,"Certificate not available")
            data=text_pdf(["Certificate of Participation",record.certificate_name,record.certificate_title,
                "Reference: "+str(record.certificate_id),"Issued: "+str(record.issued_at)])
        return Response(data,media_type="application/pdf",headers={"Cache-Control":"no-store",
            "Content-Disposition":'attachment; filename="participation-certificate.pdf"',"X-Content-Type-Options":"nosniff"})

    @app.post("/api/v1/staff/activities", status_code=204)
    def publish_campus_activity(body: campus_activities.Activity, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management","user_admin"))
            campus_activities.save(connection,body)

    @app.get("/api/v1/staff/activities")
    def campus_activity_requests(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management","user_admin"))
            return list(connection.scalars(text("SELECT * FROM portal.campus_activity_review_records()")))

    @app.put("/api/v1/staff/activities/{target}/decision", status_code=204)
    def decide_campus_activity(target: UUID, body: campus_activities.Decision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management","user_admin"))
            staff_operations.run(connection,"SELECT portal.review_campus_participation(:target,:status,:reason)",
                {"target":target,**body.model_dump()})

    @app.get("/api/v1/me/library")
    def student_library(credentials: Bearer, response: Response, q: str = Query("", max_length=80)):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_campus.library(connection, q)

    @app.put("/api/v1/me/library/{operation}/{target}", status_code=204)
    def change_library_record(operation: Literal["reserve", "cancel", "renew"], target: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.change(connection, operation, target)

    @app.get("/api/v1/me/career")
    def student_career(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_campus.career(connection)

    @app.put("/api/v1/me/career/profile", status_code=204)
    def save_career_profile(body: student_campus.CareerProfile, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.save_profile(connection, body)

    @app.put("/api/v1/me/career/openings/{target}/apply", status_code=204)
    def apply_for_career_opening(target: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.change(connection, "apply", target)

    @app.put("/api/v1/me/career/offers/{target}/decision", status_code=204)
    def respond_to_career_offer(target: UUID, body: student_campus.OfferDecision, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.change(connection, "respond", target, body.outcome)

    @app.get("/api/v1/me/alumni")
    def student_alumni(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_campus.alumni(connection)

    @app.put("/api/v1/me/alumni/{target}/request", status_code=204)
    def request_alumni_mentor(target: UUID, body: student_campus.AlumniRequest, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.change(connection, "alumni", target, body.message)

    @app.get("/api/v1/me/chat")
    def student_chat(credentials: Bearer, response: Response, contact: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_campus.chat(connection, contact)

    @app.post("/api/v1/me/chat/{contact}", status_code=204)
    def send_student_chat(contact: UUID, body: student_campus.ChatMessage, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            student_campus.send(connection, contact, body)

    @app.get("/api/v1/staff/student-chat")
    def staff_student_chat(credentials: Bearer, response: Response, contact: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor", "professor", "assistant_professor"))
            return student_campus.chat(connection, contact)

    @app.post("/api/v1/staff/student-chat/{contact}", status_code=204)
    def send_staff_student_chat(contact: UUID, body: student_campus.ChatMessage, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("mentor", "professor", "assistant_professor"), capability="mentoring")
            student_campus.send(connection, contact, body)

    @app.get("/api/v1/me/support")
    def student_support(credentials: Bearer, response: Response, assigned: bool = False):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            return support.list_tickets(connection, identity.user_id, staff=assigned)

    @app.post("/api/v1/me/support")
    async def create_support_ticket(request: Request, credentials: Bearer, response: Response):
        if credentials is None:
            raise auth.unauthorized()
        body, data = await support.read_submission(request)

        def save():
            with engine.begin() as connection:
                authenticated(connection, credentials)
                return support.submit(connection, body, data)

        response.headers["Cache-Control"] = "no-store"
        return await run_in_threadpool(save)

    @app.get("/api/v1/me/support/{ticket_id}")
    def ticket_detail(ticket_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return support.detail(connection, ticket_id)

    @app.get("/api/v1/me/support/{ticket_id}/attachment", response_class=Response)
    def ticket_attachment(ticket_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            item = support.attachment(connection, ticket_id)
        extension = item.filename.rsplit(".", 1)[-1].lower()
        return Response(item.attachment, media_type="application/octet-stream", headers={
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="attachment-{ticket_id}.{extension}"',
        })

    @app.post("/api/v1/me/support/{ticket_id}/actions")
    def ticket_action(ticket_id: UUID, body: support.TicketAction, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return support.apply_action(connection, ticket_id, body)

    @app.get("/api/v1/me/announcements")
    def student_announcements(credentials: Bearer, response: Response, announcement_id: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_services.announcements(connection, announcement_id=announcement_id)

    @app.get("/api/v1/me/announcements/{notice_id}/attachment")
    def student_notice_attachment(notice_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            document = connection.scalar(text("SELECT portal.student_notice_pdf(:id)"), {"id": notice_id})
            if document is None:
                raise HTTPException(404, "Notice attachment unavailable")
        return private_pdf(document, "notice-attachment.pdf")

    @app.get("/api/v1/staff/announcements")
    def staff_announcement_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            if not ({"announcements", "management"} & set(student_services.permissions(connection))):
                raise HTTPException(403, "Staff permission required")
            return student_services.staff_announcements(connection)

    @app.post("/api/v1/staff/announcements", status_code=204)
    def create_announcement(body: student_services.AnnouncementInput, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "announcements")
            student_services.author_announcement(connection, body)

    @app.put("/api/v1/staff/announcements/{announcement_id}/decision", status_code=204)
    def decide_announcement(announcement_id: UUID, body: student_services.RevaluationDecision, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "management")
            student_services.decide_announcement(connection, announcement_id, body)

    @app.get("/api/v1/me/fees")
    def fee_overview(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return {**fees.overview(connection), "sandbox_available": demo_enabled}

    @app.get("/api/v1/me/fees/structure", response_class=Response)
    def download_fee_structure(credentials: Bearer):
        with engine.begin() as connection:
            who = authenticated(connection, credentials)
            profile = students.read_profile(connection, who.institution, who.user_id)
            return private_pdf(fees.fee_structure(connection, profile), "fee-structure.pdf")

    @app.put("/api/v1/me/fees/invoices/{invoice_id}/payments/{payment_id}", status_code=204)
    async def start_fee_payment(invoice_id: UUID, payment_id: UUID, request: Request, credentials: Bearer,
                                method: Literal["upi", "card", "net_banking", "bank_transfer"]):
        if credentials is None:
            raise auth.unauthorized()
        proof = None
        if method == "bank_transfer":
            proof = bytes(await assignments.read_upload(request, "transfer-proof.pdf"))
        elif not demo_enabled:
            raise HTTPException(409, "Online payments are unavailable")

        def save():
            with engine.begin() as connection:
                authenticated(connection, credentials)
                fees.start(connection, invoice_id, payment_id, method, proof)

        await run_in_threadpool(save)

    @app.put("/api/v1/me/fees/sandbox/{payment_id}", status_code=204)
    def simulate_fee_payment(payment_id: UUID, body: fees.SandboxOutcome, credentials: Bearer):
        if not demo_enabled:
            raise HTTPException(404, "Sandbox payment not available")
        with engine.begin() as connection:
            authenticated(connection, credentials)
            fees.settle(connection, payment_id, body.settled, sandbox=True, note="Local sandbox verification")

    @app.get("/api/v1/me/fees/receipts/{payment_id}", response_class=Response)
    def download_fee_receipt(payment_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            who = authenticated(connection, credentials)
            profile = students.read_profile(connection, who.institution, who.user_id)
            return private_pdf(fees.receipt(connection, payment_id, profile), f"receipt-{payment_id}.pdf")

    @app.get("/api/v1/staff/finance/students")
    def finance_students(credentials: Bearer, response: Response,
                         term: Annotated[str, Query(min_length=1, max_length=180)]):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",))
            return staff_operations.rows(connection, "SELECT * FROM portal.finance_students(:term)", {"term": term})

    @app.get("/api/v1/staff/finance/invoices")
    def finance_invoice_queue(credentials: Bearer, response: Response,
                               term: Annotated[str, Query(max_length=180)] = "", overdue: bool = False):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.finance_invoice_queue(:term,:overdue)",
                                         {"term": term, "overdue": overdue})

    @app.get("/api/v1/staff/finance/invoices/export")
    def export_finance_invoices(from_on: date, through_on: date, credentials: Bearer, overdue: bool = False):
        if not 0 <= (through_on - from_on).days <= 366:
            raise HTTPException(422, "Choose a date range up to 367 days")
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"), capability="report_export")
            rows = staff_operations.rows(connection, "SELECT * FROM portal.finance_invoice_export(:start,:end,:overdue)",
                                         {"start": from_on, "end": through_on, "overdue": overdue})
        fields = ("id", "roll_number", "reference", "description", "due_on", "face_paise", "credits_paise",
                  "refunds_paise", "net_paid_paise", "outstanding_paise")
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(fields)
        for row in rows:
            writer.writerow(management_analytics.csv_label(row[key]) if isinstance(row[key], str) else row[key]
                            for key in fields)
        return Response(output.getvalue(), media_type="text/csv", headers={"Cache-Control": "no-store",
                        "Content-Disposition": 'attachment; filename="invoice-details.csv"'})

    @app.post("/api/v1/staff/finance/invoices", status_code=204)
    def issue_finance_invoice(body: staff_finance.StaffInvoiceCreate, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",), capability="finance")
            staff_finance.issue(connection, body)

    @app.post("/api/v1/staff/finance/invoices/bulk/preview")
    def preview_bulk_invoices(body: staff_finance.BulkInvoices, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",))
            return staff_finance.bulk_preview(connection, body)

    @app.post("/api/v1/staff/finance/invoices/bulk", status_code=204)
    def issue_bulk_invoices(body: staff_finance.BulkInvoices, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",), capability="finance")
            for invoice in sorted(body.invoices, key=lambda item: (item.student_id, item.reference)):
                staff_finance.issue(connection, invoice)

    @app.get("/api/v1/staff/finance/invoices/{invoice_id}/payments")
    def finance_invoice_payments(invoice_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.finance_invoice_payments(:invoice)",
                                         {"invoice": invoice_id})

    @app.get("/api/v1/me/fee-email-consent")
    def student_fee_email_consent(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return {"enabled": bool(connection.scalar(text("SELECT portal.student_fee_email_consent()")))}

    @app.put("/api/v1/me/fee-email-consent", status_code=204)
    def set_fee_email_consent(body: staff_accounts.AccountStatus, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            staff_operations.run(connection, "SELECT portal.set_student_fee_email_consent(:enabled)", body.model_dump())

    @app.get("/api/v1/staff/finance/email-reminders")
    def external_fee_policy(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return {
                "policy": connection.execute(text("SELECT * FROM portal.external_fee_policy()")).mappings().one(),
                "deliveries": staff_operations.rows(connection, "SELECT * FROM portal.external_fee_delivery_report()"),
            }

    @app.put("/api/v1/staff/finance/email-reminders", status_code=204)
    def set_external_fee_policy(body: staff_finance.ExternalFeePolicy, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="finance")
            staff_operations.run(connection, "SELECT portal.set_external_fee_policy(:enabled,:interval_days)", body.model_dump())

    @app.get("/api/v1/staff/finance/reminder-policy")
    def fee_reminder_policy(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return {"enabled": connection.scalar(text("SELECT portal.fee_reminder_policy()"))}

    @app.put("/api/v1/staff/finance/reminder-policy", status_code=204)
    def set_fee_reminder_policy(body: staff_finance.FeeReminderPolicy, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="finance")
            staff_operations.run(connection, "SELECT portal.set_fee_reminder_policy(:enabled)", body.model_dump())

    @app.put("/api/v1/staff/finance/invoices/{invoice_id}/reminder", status_code=204)
    def send_invoice_reminder(invoice_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",), capability="finance")
            staff_operations.run(connection, "SELECT portal.send_fee_reminder(:id)", {"id": invoice_id})

    def reconciliation_rows(connection: Connection, from_on: date, through_on: date):
        if not 0 <= (through_on - from_on).days <= 366:
            raise HTTPException(422, "Choose a date range up to 367 days")
        return staff_operations.rows(connection, "SELECT * FROM portal.finance_reconciliation(:start,:end)",
                                     {"start": from_on, "end": through_on})

    @app.get("/api/v1/staff/finance/reconciliation")
    def finance_reconciliation(from_on: date, through_on: date, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return reconciliation_rows(connection, from_on, through_on)

    @app.get("/api/v1/staff/finance/reconciliation/export")
    def export_finance_reconciliation(from_on: date, through_on: date, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"), capability="report_export")
            rows = reconciliation_rows(connection, from_on, through_on)
            connection.execute(text("SELECT portal.audit_staff_report_access('finance_reconciliation',NULL)"))
        fields = ("method","mode","status","payments","amount_paise")
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows(tuple(row[field] for field in fields) for row in rows)
        return Response(output.getvalue(), media_type="text/csv", headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="finance-reconciliation.csv"',
        })

    @app.get("/api/v1/staff/finance/adjustments")
    def fee_adjustment_queue(credentials: Bearer, response: Response, invoice_id: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance", "management"))
            return staff_operations.rows(connection, "SELECT * FROM portal.finance_adjustment_queue(:invoice)",
                                         {"invoice": invoice_id})

    @app.post("/api/v1/staff/finance/adjustments", status_code=204)
    def request_fee_adjustment(body: staff_finance.FeeAdjustmentRequest, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",), capability="finance")
            staff_operations.run(connection, """
              SELECT portal.request_fee_adjustment(:id,:invoice_id,:payment_id,:kind,:amount_paise,:reason)
            """, body.model_dump())

    @app.put("/api/v1/staff/finance/adjustments/{adjustment_id}/decision", status_code=204)
    def review_fee_adjustment(adjustment_id: UUID, body: staff_finance.FeeAdjustmentDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="finance")
            staff_operations.run(connection, "SELECT portal.review_fee_adjustment(:id,:outcome,:reason)",
                                 {"id": adjustment_id, **body.model_dump()})

    @app.put("/api/v1/staff/finance/adjustments/{adjustment_id}/refund", status_code=204)
    def record_fee_refund(adjustment_id: UUID, body: staff_finance.OfflineRefundReference, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("finance",), capability="finance")
            staff_operations.run(connection, "SELECT portal.record_fee_refund(:id,:reference)",
                                 {"id": adjustment_id, "reference": body.reference})

    @app.get("/api/v1/staff/fees/offline")
    def offline_payments(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            finance_access(connection, credentials)
            return fees.offline_queue(connection)

    @app.get("/api/v1/staff/fees/offline/{payment_id}/proof", response_class=Response)
    def offline_payment_proof(payment_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            finance_access(connection, credentials)
            proof = fees.offline_proof(connection, payment_id)
            connection.execute(text("SELECT portal.audit_staff_payment_download(:id)"), {"id": payment_id})
            return private_pdf(proof, f"transfer-proof-{payment_id}.pdf")

    @app.put("/api/v1/staff/fees/offline/{payment_id}/decision", status_code=204)
    def reconcile_offline_payment(payment_id: UUID, body: fees.OfflineDecision, credentials: Bearer):
        with engine.begin() as connection:
            finance_access(connection, credentials, capability="finance")
            fees.settle(connection, payment_id, body.settled, sandbox=False, note=body.note)

    @app.get("/api/v1/me/documents")
    def my_documents(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_documents.listing(connection)

    @app.put("/api/v1/me/documents/{document_id}", status_code=204)
    async def submit_student_document(document_id: UUID, kind: student_documents.DocumentKind,
                                      request: Request, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        body, data = await assignments.read_input(request)
        note = student_documents.validate_submission(body, data)

        def save():
            with engine.begin() as connection:
                who = authenticated(connection, credentials)
                student_documents.submit(connection, who.institution, who.user_id, document_id, kind, note, data)

        await run_in_threadpool(save)

    @app.get("/api/v1/me/documents/{document_id}/download", response_class=Response)
    def download_student_document(document_id: UUID, credentials: Bearer, issued: bool = False):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return private_pdf(student_documents.download(connection, document_id, issued), f"document-{document_id}.pdf")

    @app.get("/api/v1/staff/documents")
    def staff_documents(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            service_access(connection, credentials, "documents")
            return student_documents.review_queue(connection)

    @app.get("/api/v1/staff/documents/{document_id}/attachment", response_class=Response)
    def staff_document_attachment(document_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "documents")
            return private_pdf(student_documents.review_file(connection, document_id), f"proof-{document_id}.pdf")

    @app.put("/api/v1/staff/documents/{document_id}/decision", status_code=204)
    async def decide_document(document_id: UUID, decision: student_documents.Decision, request: Request, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        body, data = await assignments.read_input(request)
        note = student_documents.validate_submission(body, data)

        def save():
            with engine.begin() as connection:
                service_access(connection, credentials, "documents")
                student_documents.decide(connection, document_id, decision, note, data)

        await run_in_threadpool(save)

    @app.get("/api/v1/staff/student-services", response_model=list[str])
    def student_service_permissions(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_services.permissions(connection)

    @app.get("/api/v1/staff/leave-requests", response_model=list[student_services.LeaveReview])
    def leave_review_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            service_access(connection, credentials, "leave")
            return student_services.leave_queue(connection)

    @app.get("/api/v1/staff/leave-requests/{request_id}/proof", response_class=Response)
    def leave_review_proof(request_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "leave")
            return private_pdf(student_services.leave_proof(connection, request_id), f"leave-proof-{request_id}.pdf")

    @app.put("/api/v1/staff/leave-requests/{request_id}/decision", status_code=204)
    def review_leave(request_id: UUID, body: student_services.LeaveDecision, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "leave")
            student_services.decide_leave(connection, request_id, body)

    @app.get("/api/v1/staff/faculty-dashboard")
    def faculty_dashboard(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("professor", "assistant_professor"))
            return staff_operations.rows(connection, "SELECT * FROM portal.faculty_dashboard()")

    @app.get("/api/v1/staff/attendance-drafts")
    def attendance_drafts(credentials: Bearer, response: Response, session_id: UUID | None = None):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            teaching_access(connection, credentials)
            return academic_records.attendance_drafts(connection, session_id)

    @app.put("/api/v1/staff/attendance-drafts/{session_id}/marks/{student_id}", status_code=204)
    def save_attendance_draft(session_id: UUID, student_id: UUID, body: academic_records.DraftMark, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_attendance")
            academic_records.write_attendance_draft(connection, session_id, student_id, body)

    @app.put("/api/v1/staff/attendance-drafts/{session_id}/bulk", status_code=204)
    def save_bulk_attendance_draft(session_id: UUID, body: academic_records.BulkAttendanceDraft, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("professor", "assistant_professor"), capability="teaching_attendance")
            academic_records.write_bulk_attendance_draft(connection, session_id, body)

    @app.put("/api/v1/staff/attendance-drafts/{session_id}/publish", status_code=204)
    def publish_attendance(session_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            teaching_access(connection, credentials, capability="teaching_attendance")
            academic_records.write_attendance_draft(connection, session_id)

    @app.get("/api/v1/staff/attendance")
    def attendance_review_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            service_access(connection, credentials, "attendance")
            return student_services.attendance_review_queue(connection)

    @app.put("/api/v1/staff/attendance/{session_id}/{student_id}", status_code=204)
    def correct_attendance(session_id: UUID, student_id: UUID,
                           body: student_services.AttendanceCorrection, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "attendance")
            student_services.correct_attendance(connection, session_id, student_id, body)

    curriculum_roles = ("professor", "assistant_professor", "hod", "academic_coordinator")
    academic_review_roles = ("hod", "academic_coordinator")
    discussion_roles = ("professor", "assistant_professor", "hod")

    @app.get("/api/v1/staff/curriculum")
    def curriculum_overview(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, curriculum_roles)
            return {
                "offerings": staff_operations.rows(connection, "SELECT * FROM portal.curriculum_courses()"),
                "requests": staff_operations.rows(connection, "SELECT * FROM portal.curriculum_queue()"),
            }

    @app.post("/api/v1/staff/curriculum/requests", status_code=204)
    def curriculum_request(body: staff_teaching.CurriculumProposal, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, curriculum_roles, capability="teaching_curriculum")
            staff_operations.run(connection, """
              SELECT portal.submit_curriculum(:id,:offering,:kind,CAST(:change AS jsonb))
            """, {"id": body.id, "offering": body.offering_id, "kind": body.change.kind,
                  "change": json.dumps(body.change.model_dump(mode="json", exclude={"kind"}))})

    @app.put("/api/v1/staff/curriculum/requests/{change_id}/decision", status_code=204)
    def curriculum_decision(change_id: UUID, body: staff_teaching.CurriculumDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, academic_review_roles, capability="teaching_curriculum")
            staff_operations.run(connection, "SELECT portal.decide_curriculum(:id,:approve,:reason)",
                                 {"id": change_id, **body.model_dump()})

    @app.get("/api/v1/me/attendance/requests")
    def own_attendance_requests(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return staff_operations.rows(connection, "SELECT * FROM portal.attendance_requests ORDER BY created_at DESC LIMIT 200")

    @app.post("/api/v1/me/attendance/requests", status_code=204)
    def request_attendance_correction(body: staff_teaching.StudentAttendanceRequest, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            staff_operations.run(connection, "SELECT portal.submit_attendance_request(:id,:session_id,:reason)", body.model_dump())

    @app.get("/api/v1/staff/attendance-requests")
    def requested_attendance_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, academic_review_roles)
            return staff_operations.rows(connection, "SELECT * FROM portal.attendance_request_queue()")

    @app.put("/api/v1/staff/attendance-requests/{target}/decision", status_code=204)
    def decide_requested_attendance(target: UUID, body: staff_teaching.AttendanceRequestDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, academic_review_roles, capability="teaching_attendance")
            staff_operations.run(connection, """SELECT portal.decide_attendance_request(:target,:approve,:reason,
                :expected_status,:expected_credit,:status,:credit)""", {"target": target, **body.model_dump()})

    @app.get("/api/v1/staff/attendance-corrections")
    def scoped_attendance_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, academic_review_roles)
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_correction_queue()")

    @app.put("/api/v1/staff/attendance-corrections/{session_id}/{student_id}", status_code=204)
    def scoped_attendance_correction(session_id: UUID, student_id: UUID,
                                     body: staff_teaching.ScopedAttendanceCorrection, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, academic_review_roles, capability="teaching_attendance")
            staff_operations.run(connection, """
              SELECT portal.staff_correct_mark(:operation_id,:session,:student,:expected_status,:expected_credit,
                                               :status,:credit,:reason)
            """, {"session": session_id, "student": student_id, **body.model_dump()})

    @app.get("/api/v1/staff/discussions")
    def discussion_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, discussion_roles)
            return staff_operations.rows(connection, "SELECT * FROM portal.staff_discussions(NULL)")

    @app.get("/api/v1/staff/discussions/{ticket_id}")
    def discussion_detail(ticket_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, discussion_roles)
            rows = staff_operations.rows(connection, "SELECT * FROM portal.staff_discussions(:id)", {"id": ticket_id})
            if not rows:
                raise HTTPException(404, "Discussion unavailable in this workspace")
            return rows[0]

    @app.post("/api/v1/staff/discussions/{ticket_id}/actions", status_code=204)
    def discussion_moderation(ticket_id: UUID, body: staff_teaching.DiscussionModeration, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, discussion_roles, capability="teaching_discussions")
            staff_operations.run(connection, "SELECT portal.moderate_discussion(:ticket,:id,:action,:message)",
                                 {"ticket": ticket_id, **body.model_dump()})

    @app.get("/api/v1/staff/reports/{report}")
    def staff_report(report: staff_reporting.Report, credentials: Bearer, response: Response,
                     offering: UUID | None = None,
                     semester: Annotated[int | None, Query(ge=1, le=32767)] = None,
                     program: UUID | None = None, student: UUID | None = None,
                     offset: Annotated[int, Query(ge=0)] = 0):
        response.headers["Cache-Control"] = "no-store"
        filters = {key: value for key, value in dict(offering=offering, semester=semester,
                                                    program=program, student=student).items() if value is not None}
        with engine.begin() as connection:
            active_staff(connection, credentials, staff_reporting.REPORTS[report].roles)
            view = staff_reporting.page(connection, report, filters, offset)
            if report == "course-students" and view["items"]:
                contacts = connection.execute(text("SELECT * FROM portal.faculty_report_contacts(:offering,:students)"),
                    {"offering": offering, "students": [UUID(item["student_id"]) for item in view["items"]]}).all()
                by_student = {str(student_id): contact for student_id, contact in contacts}
                for item in view["items"]:
                    item["chat_contact"] = by_student.get(item["student_id"])
            return view

    @app.get("/api/v1/staff/reports/{report}/export")
    def export_staff_report(report: staff_reporting.Report, credentials: Bearer,
                            offering: UUID | None = None,
                            semester: Annotated[int | None, Query(ge=1, le=32767)] = None,
                            program: UUID | None = None, student: UUID | None = None):
        filters = {key: value for key, value in dict(offering=offering, semester=semester,
                                                    program=program, student=student).items() if value is not None}
        with engine.begin() as connection:
            active_staff(connection, credentials, staff_reporting.REPORTS[report].roles, capability="report_export")
            return staff_reporting.export(connection, report, filters)

    @app.get("/api/v1/staff/academic-alert-policy", response_model=staff_reporting.AcademicAlertPolicy)
    def academic_alert_policy(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return connection.execute(text("SELECT * FROM portal.staff_academic_alert_policy()")).mappings().one()

    @app.put("/api/v1/staff/academic-alert-policy", status_code=204)
    def update_academic_alert_policy(body: staff_reporting.AcademicAlertPolicy, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="guardian_policy")
            if not connection.scalar(
                text("SELECT portal.set_staff_academic_alert_policy(:quiz_percent,:marks_percent)"), body.model_dump()
            ):
                raise HTTPException(403, "The academic alert policy is unavailable")


    @app.get("/api/v1/staff/management/analytics")
    def management_overview(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            summary = connection.scalar(text("SELECT portal.management_analytics_summary()"))
        return {
            "summary": summary,
            "reports": [{"topic": topic, "title": report[0]} for topic, report in management_analytics.REPORTS.items()],
        }

    @app.get("/api/v1/staff/management/analytics/{topic}")
    def management_report(topic: management_analytics.Topic, credentials: Bearer, response: Response,
                          group: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
                          limit: Annotated[int, Query(ge=1, le=100)] = 25,
                          offset: Annotated[int, Query(ge=0)] = 0):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return management_analytics.page(connection, topic, group, limit, offset)

    @app.get("/api/v1/staff/management/analytics/{topic}/export")
    def export_management_report(topic: management_analytics.Topic, credentials: Bearer,
                                 group: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
                                 format: management_analytics.ExportFormat = "csv"):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="report_export")
            report = management_analytics.export(connection, topic, group, format)
            connection.execute(text("SELECT portal.audit_staff_report_access('management_analytics',NULL)"))
            return report

    @app.get("/api/v1/staff/management/work")
    def management_work_counts(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            return staff_operations.rows(connection, "SELECT * FROM portal.management_work_counts()")

    @app.get("/api/v1/staff/management/work-summary.csv")
    def export_management_work_summary(credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="report_export")
            counters = staff_operations.rows(connection, "SELECT * FROM portal.management_work_counts()")
            connection.execute(text("SELECT portal.audit_staff_report_access('operations_summary',NULL)"))
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("category", "open_count"))
        writer.writerows((row["category"], row["total"]) for row in counters)
        return Response(output.getvalue(), media_type="text/csv", headers={
            "Cache-Control": "no-store",
            "Content-Disposition": 'attachment; filename="operations-summary.csv"',
        })

    @app.get("/api/v1/staff/management/work/{category}")
    def management_work_queue(category: Literal["approvals", "admissions", "payments", "support"],
                              credentials: Bearer, response: Response,
                              limit: Annotated[int, Query(ge=1, le=100)] = 25,
                              offset: Annotated[int, Query(ge=0, le=100000)] = 0):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",))
            payload = connection.execute(text("""
                SELECT coalesce((SELECT jsonb_agg(to_jsonb(w) ORDER BY w.updated_at DESC,w.id)
                                 FROM portal.management_work_page(:category,:limit,:offset) w),'[]'::jsonb) AS items,
                       coalesce((SELECT total FROM portal.management_work_counts() WHERE category=:category),0) AS total
            """), {"category": category, "limit": limit, "offset": offset}).mappings().one()
            return dict(payload)

    @app.get("/api/v1/staff/marks")
    def marks_queue(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("professor", "assistant_professor", "hod", "exam_cell"))
            return staff_operations.rows(connection, "SELECT * FROM portal.mark_queue()")

    @app.get("/api/v1/staff/marks/candidates")
    def marks_candidates(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",))
            return staff_operations.rows(connection, "SELECT * FROM portal.mark_candidates() LIMIT 200")

    @app.get("/api/v1/staff/marks/grade-policy")
    def staff_grade_policy(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management", "exam_cell"))
            return {"bands": connection.scalar(text("SELECT portal.staff_grade_policy()"))}

    @app.put("/api/v1/staff/marks/grade-policy", status_code=204)
    def update_staff_grade_policy(body: staff_marks.GradePolicy, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("management",), capability="approval_decisions")
            staff_operations.run(connection, "SELECT portal.set_staff_grade_policy(CAST(:bands AS jsonb))", {
                "bands": json.dumps([band.model_dump() for band in sorted(body.bands, key=lambda band: -band.minimum)]),
            })

    @app.post("/api/v1/staff/marks", status_code=204)
    def open_marks_draft(body: staff_marks.MarksDraft, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",), capability="teaching_marks")
            staff_operations.run(connection, "SELECT portal.open_marks(:id,:student_id,:semester_id,:gpa_scale)",
                                 body.model_dump())

    @app.put("/api/v1/staff/marks/{result_id}/offerings/{offering_id}", status_code=204)
    def update_marks(result_id: UUID, offering_id: UUID, body: staff_marks.MarkCommand, credentials: Bearer):
        roles = {"limits": ("exam_cell",), "submit": ("professor", "assistant_professor"),
                 "accept": ("hod", "exam_cell"), "return": ("hod", "exam_cell"), "finalize": ("exam_cell",)}
        try:
            with engine.begin() as connection:
                active_staff(connection, credentials, roles[body.action], capability="teaching_marks")
                staff_operations.run(connection,
                    "SELECT portal.change_mark(:result,:offering,:action,:value,:external_limit,:grade)",
                    {"result": result_id, "offering": offering_id, **body.model_dump()})
        except IntegrityError as error:
            if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "staff_grade_band":
                raise HTTPException(422, "Grade does not match the institution grading bands.") from None
            raise

    @app.get("/api/v1/staff/exam-cell/offerings")
    def exam_cell_offerings(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",))
            return staff_operations.rows(connection, "SELECT * FROM portal.exam_cell_offerings()")

    @app.get("/api/v1/staff/exam-cell/offerings/{offering_id}/exams")
    def exam_cell_schedule(offering_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",))
            return staff_operations.rows(connection, "SELECT * FROM portal.exam_cell_schedule(:offering)",
                                         {"offering": offering_id})

    @app.put("/api/v1/staff/exam-cell/offerings/{offering_id}/exams/{exam_id}", status_code=204)
    def exam_cell_save(offering_id: UUID, exam_id: UUID, body: staff_exams.StaffExamSchedule, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",), capability="exam_administration")
            staff_operations.run(connection, """
                SELECT portal.save_exam_session(:exam,:offering,:title,:starts_at,:ends_at,:room,:status,:published)
            """, {"exam": exam_id, "offering": offering_id, **body.model_dump()})

    @app.get("/api/v1/staff/exam-cell/exams/{exam_id}/roster")
    def exam_cell_roster(exam_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",))
            return staff_operations.rows(connection, "SELECT * FROM portal.exam_cell_roster(:exam)", {"exam": exam_id})

    @app.put("/api/v1/staff/exam-cell/exams/{exam_id}/eligibility/{user_id}", status_code=204)
    def exam_cell_eligibility(exam_id: UUID, user_id: UUID,
                              body: staff_exams.ExamEligibilityDecision, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",), capability="exam_administration")
            staff_operations.run(connection, "SELECT portal.set_exam_eligibility(:exam,:user,:eligibility,:reason)",
                                 {"exam": exam_id, "user": user_id, **body.model_dump()})

    @app.put("/api/v1/staff/exam-cell/exams/{exam_id}/hall-tickets/{user_id}", status_code=204)
    def exam_cell_issue(exam_id: UUID, user_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            active_staff(connection, credentials, ("exam_cell",), capability="exam_administration")
            staff_exams.issue_ticket(connection, exam_id, user_id)

    def legacy_ticket_access(connection: Connection, credentials: HTTPAuthorizationCredentials | None) -> None:
        service_access(connection, credentials, "exam")
        if connection.scalar(text("SELECT EXISTS(SELECT 1 FROM portal.staff_profiles)")):
            raise HTTPException(403, "Use the Exam Cell workspace for hall tickets")

    @app.get("/api/v1/staff/hall-tickets/eligible", response_model=list[student_services.TicketCandidate])
    def ticket_candidates(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            legacy_ticket_access(connection, credentials)
            return student_services.ticket_queue(connection)

    @app.put("/api/v1/staff/exams/{exam_id}/hall-tickets/{user_id}", status_code=204)
    async def issue_hall_ticket(exam_id: UUID, user_id: UUID, request: Request, credentials: Bearer):
        if credentials is None:
            raise auth.unauthorized()
        document = await assignments.read_upload(request, "hall-ticket.pdf")

        def issue():
            with engine.begin() as connection:
                legacy_ticket_access(connection, credentials)
                student_services.issue_ticket(connection, exam_id, user_id, document)

        await run_in_threadpool(issue)

    @app.get("/api/v1/me/exams", response_model=list[exams_results.Exam])
    def student_exams(
        credentials: Bearer, response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return exams_results.exams(connection, limit, offset)

    @app.get(
        "/api/v1/me/exams/{exam_id}/hall-ticket",
        response_class=Response,
        responses={200: {"content": {"application/pdf": {}}}, 404: {"description": "Hall ticket not available"}},
    )
    def download_hall_ticket(exam_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            authenticated(connection, credentials)
            pdf = exams_results.hall_ticket(connection, exam_id)
        return Response(pdf, media_type="application/pdf", headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="hall-ticket-{exam_id}.pdf"',
            "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/v1/me/results", response_model=list[exams_results.Result])
    def student_results(
        credentials: Bearer, response: Response,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return exams_results.results(connection, limit, offset)

    @app.get("/api/v1/me/results/transcript", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
    def student_transcript(credentials: Bearer):
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            profile = students.read_profile(connection, identity.institution, identity.user_id)
            results = exams_results.transcript_results(connection)
        return private_pdf(exams_results.result_pdf(profile, results, transcript=True), "transcript.pdf")

    @app.get("/api/v1/me/results/{result_id}/marksheet", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
    def student_marksheet(result_id: UUID, credentials: Bearer):
        with engine.begin() as connection:
            identity = authenticated(connection, credentials)
            result = exams_results.result_detail(connection, result_id)
            profile = students.read_profile(connection, identity.institution, identity.user_id)
        return private_pdf(exams_results.result_pdf(profile, [result], transcript=False), f"marksheet-{result_id}.pdf")

    @app.get("/api/v1/me/results/{result_id}/revaluations")
    def result_revaluations(result_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            exams_results.result_detail(connection, result_id)
            return student_services.revaluations(connection, result_id)

    @app.post("/api/v1/me/results/{result_id}/revaluations")
    def request_revaluation(result_id: UUID, body: student_services.RevaluationRequest, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return student_services.request_revaluation(connection, result_id, body)

    @app.get("/api/v1/staff/revaluations")
    def staff_revaluations(credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            if not ({"revaluation", "management"} & set(student_services.permissions(connection))):
                raise HTTPException(403, "Staff permission required")
            return student_services.revaluation_queue(connection)

    @app.put("/api/v1/staff/revaluations/{request_id}/proposal", status_code=204)
    def revaluation_proposal(request_id: UUID, body: student_services.RevaluationProposal, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "revaluation")
            student_services.propose_revaluation(connection, request_id, body)

    @app.put("/api/v1/staff/revaluations/{request_id}/decision", status_code=204)
    def revaluation_decision(request_id: UUID, body: student_services.RevaluationDecision, credentials: Bearer):
        with engine.begin() as connection:
            service_access(connection, credentials, "management")
            student_services.decide_revaluation(connection, request_id, body)

    @app.get("/api/v1/me/results/{result_id}", response_model=exams_results.ResultDetail)
    def student_result_detail(result_id: UUID, credentials: Bearer, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as connection:
            authenticated(connection, credentials)
            return exams_results.result_detail(connection, result_id)

    return app
