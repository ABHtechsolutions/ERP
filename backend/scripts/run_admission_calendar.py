"""Synchronize one institution's interview calendar through CalDAV or a private outbox."""

import argparse
import base64
import hashlib
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from sqlalchemy import Engine, create_engine, text

from app.core.portal_mail import valid_https_url
from app.modules.admissions import calendar_event

logger = logging.getLogger(__name__)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(repr=False)
class CalDav:
    collection: str
    username: str
    password: str

    def __post_init__(self):
        from urllib.parse import urlsplit
        if not valid_https_url(self.collection) or urlsplit(self.collection).query or not self.collection.endswith("/"):
            raise ValueError("Configure an HTTPS CalDAV calendar collection URL ending with /")
        if not self.username or not self.password or ":" in self.username:
            raise ValueError("Configure the CalDAV username and application password")

    def put(self, name: str, content: bytes, etag: str | None) -> str:
        auth = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        headers = {"Authorization": "Basic " + auth, "Content-Type": "text/calendar; charset=utf-8"}
        headers["If-Match" if etag else "If-None-Match"] = etag or "*"
        opener = build_opener(NoRedirect())
        url = self.collection + name
        try:
            with opener.open(Request(url, data=content, headers=headers, method="PUT"), timeout=5) as result:
                remote_etag = result.headers.get("ETag")
                if remote_etag and not remote_etag.startswith("W/"):
                    return remote_etag
        except HTTPError as error:
            if error.code != 412:
                raise OSError("Calendar provider rejected the update") from None
        # Recover a previously accepted write whose response was lost, without overwriting an external edit.
        with opener.open(Request(url, headers={"Authorization": "Basic " + auth}), timeout=5) as result:
            body = result.read(len(content) + 1)
            remote_etag = result.headers.get("ETag")
        if body != content or not remote_etag or remote_etag.startswith("W/"):
            raise OSError("Calendar provider conflict requires review")
        return remote_etag


class SyntheticCalendar:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.is_symlink() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
            raise ValueError("Synthetic calendar requires a private directory owned by this user")

    def put(self, name: str, content: bytes, etag: str | None) -> str:
        target = self.directory / name
        if target.exists():
            current = target.read_bytes()
            actual = '"' + hashlib.sha256(current).hexdigest() + '"'
            if etag != actual and current != content:
                raise OSError("Synthetic calendar conflict")
        elif etag:
            raise OSError("Synthetic calendar event missing")
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as output:
            staging = Path(output.name)
            try:
                output.write(content)
                output.flush()
                os.replace(staging, target)
            finally:
                staging.unlink(missing_ok=True)
        return '"' + hashlib.sha256(content).hexdigest() + '"'


def run(engine: Engine, school: str, provider, *, synthetic: bool) -> int:
    synced = 0
    for _ in range(100):
        with engine.begin() as connection:
            row = connection.execute(text("SELECT * FROM portal.next_admission_calendar(:school,:synthetic)"),
                                     {"school": school, "synthetic": synthetic}).mappings().one_or_none()
            if row is None:
                break
            content = calendar_event(row["admission_id"], row).encode()
            try:
                etag = provider.put(f"{row['campus']}-{row['admission_id']}.ics", content, row["etag"])
            except (OSError, ValueError):
                logger.warning("Admissions calendar sync failed and will be retried")
                success, etag = False, None
            else:
                success = True
                synced += 1
            connection.execute(text("SELECT portal.finish_admission_calendar(:campus,:application,:version,:cancelled,:etag,:success)"),
                {"campus": row["campus"], "application": row["admission_id"], "version": row["sequence"],
                 "cancelled": row["cancelled"], "etag": etag, "success": success})
    return synced


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--institution", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic-outbox", type=Path)
    mode.add_argument("--caldav", action="store_true")
    args = parser.parse_args()
    provider = SyntheticCalendar(args.synthetic_outbox) if args.synthetic_outbox else CalDav(
        os.environ["PORTAL_ADMISSIONS_CALDAV_URL"], os.environ["PORTAL_ADMISSIONS_CALDAV_USER"],
        os.environ["PORTAL_ADMISSIONS_CALDAV_PASSWORD"])
    engine = create_engine(os.environ["PORTAL_CALENDAR_WORKER_DATABASE_URL"], hide_parameters=True,
                           pool_size=1, max_overflow=0, pool_pre_ping=True,
                           connect_args={"connect_timeout": 5, "prepare_threshold": None})
    try:
        print(f"Interview calendars synchronized: {run(engine, args.institution, provider, synthetic=args.synthetic_outbox is not None)}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
