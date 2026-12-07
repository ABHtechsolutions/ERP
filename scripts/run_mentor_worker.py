"""Run the mentor automation pass from a scheduler with separately scoped credentials."""

import argparse
import logging
import os
import smtplib
import ssl
import tempfile
import time
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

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


def demo_delivery(directory: Path):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def deliver(campus, case_id, destination):
        if not destination.lower().endswith((".test", ".example", ".invalid")):
            raise ValueError("Synthetic delivery requires a reserved domain.")
        destination_file = directory / f"{campus}-{case_id}.eml"
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
            staging = Path(output.name)
            try:
                output.write(f"To: {destination}\nSubject: College follow-up\n\nPlease contact the college office.\n")
                output.flush()
                try:
                    os.link(staging, destination_file)
                except FileExistsError:
                    pass
            finally:
                staging.unlink()

    return deliver


def smtp_delivery():
    host = os.environ["PORTAL_GUARDIAN_SMTP_HOST"]
    sender = os.environ["PORTAL_GUARDIAN_FROM"]
    port = int(os.getenv("PORTAL_GUARDIAN_SMTP_PORT", "465"))
    username = os.getenv("PORTAL_GUARDIAN_SMTP_USER")
    password = os.environ["PORTAL_GUARDIAN_SMTP_PASSWORD"] if username else None

    def deliver(campus, case_id, destination):
        message = EmailMessage()
        message["From"] = sender
        message["To"] = destination
        message["Subject"] = "College follow-up"
        message["Message-ID"] = f"<{campus}.{case_id}@{sender.rsplit('@', 1)[-1]}>"
        message.set_content("Please contact the college office about a scheduled follow-up.")
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=5) as server:
            if username:
                server.login(username, password)
            server.send_message(message)

    return deliver


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic-outbox", type=Path)
    mode.add_argument("--smtp", action="store_true")
    mode.add_argument("--risk-only", action="store_true")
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
    engine = create_engine(os.environ["PORTAL_MENTOR_WORKER_DATABASE_URL"])
    try:
        while True:
            try:
                delivered = run(engine, delivery)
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
