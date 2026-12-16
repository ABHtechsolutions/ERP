"""Work out the real client address for rate limits and audit records.

The website's server calls this API, so the socket address is the website's, not the user's. The website passes
the user's address in X-Forwarded-For. That header is believed only when PORTAL_TRUSTED_PROXY_HOPS says how many
trusted hops append to it (0 = ignore the header, the safe default). With 1, the last entry is used; a client
cannot spoof it because the trusted hop adds the real address last.
"""
import ipaddress
import os

from fastapi import Request


def trusted_hops() -> int:
    try:
        return min(max(int(os.getenv("PORTAL_TRUSTED_PROXY_HOPS", "0")), 0), 5)
    except ValueError:
        return 0


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client is not None else "unknown"
    hops = trusted_hops()
    if hops == 0:
        return peer
    forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    if len(forwarded) < hops:
        return peer
    try:
        return str(ipaddress.ip_address(forwarded[-hops]))
    except ValueError:
        return peer
