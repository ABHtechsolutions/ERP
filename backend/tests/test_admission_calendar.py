from email.message import Message
from io import BytesIO
from urllib.error import HTTPError

import pytest

from scripts import run_admission_calendar as calendar


class Reply(BytesIO):
    def __init__(self, content=b"", etag='"revision"'):
        super().__init__(content)
        self.headers = Message()
        if etag:
            self.headers["ETag"] = etag


def test_caldav_conditional_writes_and_lost_response(monkeypatch):
    pending = []
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            assert timeout == 5
            item = pending.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(calendar, "build_opener", lambda *args: Opener())
    provider = calendar.CalDav("https://calendar.example.test/interviews/", "synthetic", "synthetic-password")
    content = b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"
    pending.append(Reply())
    assert provider.put("event.ics", content, None) == '"revision"'
    assert requests[-1].get_header("If-none-match") == "*"
    assert requests[-1].method == "PUT" and requests[-1].data == content
    pending.append(Reply(etag='"revision2"'))
    assert provider.put("event.ics", content, '"revision"') == '"revision2"'
    assert requests[-1].get_header("If-match") == '"revision"'
    conflict = lambda: HTTPError("https://calendar.example.test/", 412, "Precondition", {}, None)
    pending.extend([conflict(), Reply(content, '"revision2"')])
    assert provider.put("event.ics", content, '"revision"') == '"revision2"'
    assert requests[-1].get_method() == "GET"
    pending.extend([conflict(), Reply(b"external edit", '"external"')])
    with pytest.raises(OSError, match="conflict"):
        provider.put("event.ics", content, '"revision"')
    assert not pending
    for url in ("http://calendar.example.test/", "https://calendar.example.test/no-slash", "https://calendar.example.test/?token=secret"):
        with pytest.raises(ValueError):
            calendar.CalDav(url, "synthetic", "synthetic-password")
    assert "synthetic-password" not in repr(provider)


def test_synthetic_calendar_preserves_external_changes(tmp_path):
    provider = calendar.SyntheticCalendar(tmp_path)
    first = provider.put("event.ics", b"first", None)
    assert provider.put("event.ics", b"first", None) == first
    (tmp_path / "event.ics").write_bytes(b"external")
    with pytest.raises(OSError, match="conflict"):
        provider.put("event.ics", b"new", first)
    assert (tmp_path / "event.ics").read_bytes() == b"external"
