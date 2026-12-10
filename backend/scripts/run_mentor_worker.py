"""Run the mentor automation pass from a scheduler with separately scoped credentials."""

import argparse
import logging
import os
import tempfile
import time
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.core import portal_mail

LOGGER = logging.getLogger(__name__)


def run(engine: Engine, deliver) -> int:
    with engine.begin() as connection:
        connection.execute(text("SELECT portal.refresh_mentor_risk_notices()"))
    if deliver is None:
        return 0
    sent = 0
    for _ in range(100):
        with engine.begin() as connection:
            row = connection.execute(text("SELECT * FROM portal.next_guardian_message()")).mappings().one_or_none()
            if row is None:
                break
            try:
                deliver(row["campus"], row["case_id"], row["destination"])
            except (OSError, ValueError):
                LOGGER.warning("Guardian delivery failed and will be retried")
                delivered = False
            else:
                delivered = True
                sent += 1
            connection.execute(text("SELECT portal.finish_guardian_message(:campus,:case_id,:delivered)"),
                               {"campus": row["campus"], "case_id": row["case_id"], "delivered": delivered})
    return sent


APPLICANT_SUBJECT = "Admissions update"
APPLICANT_BODY = "There is an update on your application. Check the Applicant Portal or contact Admissions."


def run_applicant_updates(engine: Engine, deliver, *, synthetic: bool) -> int:
    sent = 0
    for _ in range(100):
        with engine.begin() as connection:
            row = connection.execute(text("SELECT * FROM portal.next_applicant_update(:synthetic)"),
                                     {"synthetic": synthetic}).mappings().one_or_none()
            if row is None:
                break
            try:
                deliver(row["campus"], row["event_id"], row["destination"])
            except (OSError, ValueError):
                LOGGER.warning("Applicant update could not be delivered")
                delivered = False
            else:
                delivered = True
                sent += 1
            connection.execute(text("SELECT portal.finish_applicant_update(:campus,:event_id,:delivered)"),
                               {"campus": row["campus"], "event_id": row["event_id"], "delivered": delivered})
    return sent


def run_fee_email_reminders(engine: Engine, deliver, *, synthetic: bool) -> int:
    with engine.begin() as connection:
        connection.execute(text("SELECT portal.queue_external_fee_reminders()"))
    sent = 0
    for _ in range(100):
        with engine.begin() as connection:
            row = connection.execute(text("SELECT * FROM portal.next_external_fee_reminder(:synthetic)"),
                                     {"synthetic": synthetic}).mappings().one_or_none()
            if row is None:
                break
            try:
                deliver(row["campus"], row["event_id"], row["destination"])
            except (OSError, ValueError):
                LOGGER.warning("Fee reminder delivery failed and will be retried")
                delivered = False
            else:
                delivered = True
                sent += 1
            connection.execute(text("SELECT portal.finish_external_fee_reminder(:campus,:event_id,:success)"),
                               {"campus": row["campus"], "event_id": row["event_id"], "success": delivered})
    return sent


def demo_delivery(directory: Path, *, subject="College follow-up", body="Please contact the college office."):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def deliver(campus, case_id, destination):
        if not destination.lower().endswith((".test", ".example", ".invalid")):
            raise ValueError("Synthetic delivery requires a reserved domain.")
        destination_file = directory / f"{campus}-{case_id}.eml"
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
            staging = Path(output.name)
            try:
                output.write(f"To: {destination}\nSubject: {subject}\n\n{body}\n")
                output.flush()
                try:
                    os.link(staging, destination_file)
                except FileExistsError:
                    pass
            finally:
                staging.unlink()

    return deliver


def smtp_delivery(*, prefix="GUARDIAN", subject="College follow-up",
                  body="Please contact the college office about a scheduled follow-up."):
    settings = portal_mail.configured(prefix)

    def deliver(campus, case_id, destination):
        message_id = f"<{campus}.{case_id}@{settings.sender.domain}>"
        if not portal_mail.deliver(prefix, settings, destination, subject, body, message_id=message_id):
            raise OSError("SMTP did not accept the message")

    return deliver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic-outbox", type=Path)
    mode.add_argument("--smtp", action="store_true")
    mode.add_argument("--risk-only", action="store_true")
    parser.add_argument("--applicant-updates", action="store_true")
    parser.add_argument("--fee-reminder-email", action="store_true")
    parser.add_argument("--monthly-logistics", action="store_true")
    parser.add_argument("--fee-reminders", action="store_true", help="Deliver enabled institutions’ overdue portal reminders.")
    parser.add_argument("--interval-seconds", type=int, help="Repeat at this interval instead of running once.")
    args = parser.parse_args()
    if args.interval_seconds is not None and args.interval_seconds < 1:
        parser.error("--interval-seconds must be positive")
    delivery = None
    if args.smtp:
        delivery = smtp_delivery()
    elif args.synthetic_outbox is not None:
        delivery = demo_delivery(args.synthetic_outbox)
    if args.applicant_updates and args.risk_only:
        parser.error("--applicant-updates requires an email delivery mode")
    applicant_delivery = None
    if args.applicant_updates:
        if args.synthetic_outbox is not None:
            applicant_delivery = demo_delivery(args.synthetic_outbox / "applicants",
                                               subject=APPLICANT_SUBJECT, body=APPLICANT_BODY)
        else:
            applicant_delivery = smtp_delivery(prefix="ADMISSIONS", subject=APPLICANT_SUBJECT, body=APPLICANT_BODY)
    fee_delivery = None
    if args.fee_reminder_email:
        if args.risk_only:
            parser.error("--fee-reminder-email requires an email delivery mode")
        reminder_body = "Please check your college portal for an overdue fee update or contact Finance."
        if args.synthetic_outbox is not None:
            fee_delivery = demo_delivery(args.synthetic_outbox / "fee-reminders",
                                        subject="College fee reminder", body=reminder_body)
        else:
            fee_delivery = smtp_delivery(prefix="FEE_REMINDER", subject="College fee reminder", body=reminder_body)
    engine = create_engine(os.environ["PORTAL_MENTOR_WORKER_DATABASE_URL"])
    try:
        while True:
            try:
                delivered = run(engine, delivery)
                if fee_delivery is not None:
                    fee_sent = run_fee_email_reminders(engine, fee_delivery, synthetic=args.synthetic_outbox is not None)
                    print(f"Fee reminder emails delivered: {fee_sent}", flush=True)
                if applicant_delivery:
                    applicant_sent = run_applicant_updates(engine, applicant_delivery,
                                                           synthetic=args.synthetic_outbox is not None)
                    print(f"Applicant messages delivered: {applicant_sent}", flush=True)
                if args.monthly_logistics:
                    with engine.begin() as connection:
                        billed = connection.scalar(text("SELECT portal.bill_monthly_logistics()"))
                    print(f"Monthly logistics invoices issued: {billed}", flush=True)
                if args.fee_reminders:
                    with engine.begin() as connection:
                        reminders = connection.scalar(text("SELECT portal.deliver_scheduled_fee_reminders()"))
                    print(f"Fee reminders delivered: {reminders}", flush=True)
            except SQLAlchemyError:
                if args.interval_seconds is None:
                    raise
                LOGGER.error("Mentor worker could not complete the database pass")
            else:
                print(f"Guardian messages delivered: {delivered}", flush=True)
            if args.interval_seconds is None:
                break
            time.sleep(args.interval_seconds)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
