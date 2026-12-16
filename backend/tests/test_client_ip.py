from starlette.requests import Request

from app.core.client_ip import client_ip


def make(peer="10.0.0.5", forwarded=None):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"})


def test_ignores_forwarded_header_by_default(monkeypatch):
    monkeypatch.delenv("PORTAL_TRUSTED_PROXY_HOPS", raising=False)
    assert client_ip(make(forwarded="203.0.113.9")) == "10.0.0.5"


def test_uses_last_entry_from_one_trusted_hop(monkeypatch):
    monkeypatch.setenv("PORTAL_TRUSTED_PROXY_HOPS", "1")
    # A client-supplied first entry cannot override the address the trusted hop appended.
    assert client_ip(make(forwarded="6.6.6.6, 203.0.113.9")) == "203.0.113.9"


def test_falls_back_to_peer_when_header_missing_short_or_invalid(monkeypatch):
    monkeypatch.setenv("PORTAL_TRUSTED_PROXY_HOPS", "2")
    assert client_ip(make(forwarded="203.0.113.9")) == "10.0.0.5"
    monkeypatch.setenv("PORTAL_TRUSTED_PROXY_HOPS", "1")
    assert client_ip(make(forwarded="not-an-ip")) == "10.0.0.5"
    assert client_ip(make()) == "10.0.0.5"


def test_bad_hop_setting_is_treated_as_zero(monkeypatch):
    monkeypatch.setenv("PORTAL_TRUSTED_PROXY_HOPS", "many")
    assert client_ip(make(forwarded="203.0.113.9")) == "10.0.0.5"
