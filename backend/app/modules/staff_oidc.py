"""Authorization-code OIDC sign-in for explicitly linked Staff accounts."""

import base64
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, text

from app.core.portal_mail import valid_https_url
from app.modules import auth, staff_mfa

STATE_COOKIE = "__Host-staff_oidc_state"
GRANT_COOKIE = "__Host-staff_oidc_grant"
CALLBACK = "/api/v1/staff/auth/oidc/callback"


@dataclass(frozen=True, repr=False)
class Provider:
    institution: str
    issuer: str
    authorization_url: str
    token_url: str
    jwks_url: str
    client_id: str
    client_secret: str
    callback_url: str

    @classmethod
    def configured(cls):
        keys = ("INSTITUTION", "ISSUER", "AUTHORIZATION_URL", "TOKEN_URL", "JWKS_URL",
                "CLIENT_ID", "CLIENT_SECRET", "CALLBACK_URL")
        values = tuple(os.getenv("PORTAL_STAFF_OIDC_" + key, "") for key in keys)
        if not any(values):
            return None
        if not all(values) or not all(valid_https_url(values[i]) for i in (1, 2, 3, 4, 7)):
            raise ValueError("Staff OIDC requires complete settings and HTTPS endpoints")
        callback = urlsplit(values[7])
        if callback.path != CALLBACK or callback.query:
            raise ValueError("Staff OIDC callback must use the Staff OIDC callback route")
        return cls(*values)


class Finish(BaseModel):
    factor: str | None = Field(default=None, max_length=64, repr=False)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(url: str, fields: dict | None = None) -> dict:
    body = urlencode(fields).encode() if fields is not None else None
    request = Request(url, data=body, headers={"Accept": "application/json"})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        data = response.read(128 * 1024 + 1)
    if len(data) > 128 * 1024:
        raise ValueError("OIDC response exceeded size limit")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def sign(secret: str, audience: str, values: dict, lifetime: int) -> str:
    return jwt.encode({**values, "aud": audience, "exp": datetime.now(UTC) + timedelta(seconds=lifetime)},
                      secret, algorithm="HS256")


def read(secret: str, audience: str, token: str | None) -> dict:
    if not token:
        raise auth.unauthorized()
    try:
        return jwt.decode(token, secret, algorithms=["HS256"], audience=audience,
                          options={"require": ["exp", "aud"]})
    except jwt.InvalidTokenError:
        raise auth.unauthorized() from None


def start(provider: Provider, secret: str) -> tuple[str, str]:
    values = {"state": str(uuid4()), "nonce": secrets.token_urlsafe(32), "verifier": secrets.token_urlsafe(48),
              "issuer": provider.issuer, "institution": provider.institution}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(values["verifier"].encode()).digest()).rstrip(b"=").decode()
    fields = {"client_id": provider.client_id, "redirect_uri": provider.callback_url, "response_type": "code",
              "scope": "openid", "state": values["state"], "nonce": values["nonce"],
              "code_challenge": challenge, "code_challenge_method": "S256"}
    separator = "&" if "?" in provider.authorization_url else "?"
    return provider.authorization_url + separator + urlencode(fields), sign(secret, "staff-oidc-state", values, 300)


def callback(engine: Engine, provider: Provider, secret: str, cookie: str | None, code: str, state: str) -> str:
    values = read(secret, "staff-oidc-state", cookie)
    if (values.get("issuer"), values.get("institution")) != (provider.issuer, provider.institution):
        raise auth.unauthorized()
    if not secrets.compare_digest(state, values["state"]):
        raise auth.unauthorized()
    with engine.begin() as connection:
        if not connection.scalar(text("SELECT portal.consume_staff_oidc_exchange(:id,:expires)"),
                                 {"id": UUID(values["state"]), "expires": datetime.fromtimestamp(values["exp"], UTC)}):
            raise auth.unauthorized()
    try:
        response = request_json(provider.token_url, {
            "grant_type": "authorization_code", "client_id": provider.client_id,
            "client_secret": provider.client_secret, "redirect_uri": provider.callback_url,
            "code": code, "code_verifier": values["verifier"],
        })
        token = response["id_token"]
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
            raise ValueError("Unexpected ID token header")
        keys = request_json(provider.jwks_url)["keys"]
        matched = [key for key in keys if isinstance(key, dict) and key.get("kid") == header["kid"]
                   and key.get("kty") == "RSA" and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"]
        if len(matched) != 1:
            raise ValueError("Unknown or ambiguous signing key")
        claims = jwt.decode(token, jwt.PyJWK.from_dict(matched[0], algorithm="RS256"), algorithms=["RS256"],
                            audience=provider.client_id, issuer=provider.issuer,
                            options={"require": ["exp", "iat", "iss", "sub", "aud", "nonce"]})
        if claims["nonce"] != values["nonce"] or not claims["sub"] or len(claims["sub"]) > 255:
            raise ValueError("Invalid ID token claims")
        audience = claims["aud"]
        if (isinstance(audience, list) and len(audience) > 1 or "azp" in claims) and claims.get("azp") != provider.client_id:
            raise ValueError("Invalid authorized party")
        if datetime.fromtimestamp(claims["iat"], UTC) < datetime.now(UTC) - timedelta(minutes=5):
            raise ValueError("Stale ID token")
    except (jwt.PyJWTError, KeyError, TypeError, ValueError, OverflowError, OSError, NotImplementedError):
        raise auth.unauthorized() from None
    return sign(secret, "staff-oidc-grant", {"id": str(uuid4()), "issuer": provider.issuer,
                "institution": provider.institution, "subject": claims["sub"]}, 180)


def finish(engine: Engine, provider: Provider, secret: str, cookie: str | None, factor: str | None) -> auth.Tokens:
    grant = read(secret, "staff-oidc-grant", cookie)
    if (grant.get("issuer"), grant.get("institution")) != (provider.issuer, provider.institution):
        raise auth.unauthorized()
    lookup = text("SELECT * FROM portal.staff_oidc_account(:campus,:issuer,:subject)")
    params = {"campus": provider.institution, "issuer": provider.issuer, "subject": grant["subject"]}
    with engine.begin() as connection:
        account = connection.execute(lookup, params).one_or_none()
        if account is None:
            raise auth.unauthorized()
        staff_mfa.lock_account(connection, account.user_id)
        if connection.execute(lookup, params).one_or_none() != account:
            raise auth.unauthorized()
        if staff_mfa.enrolled(connection, account.institution_id, account.user_id) and not factor:
            raise HTTPException(428, "Enter the code from your authenticator or a recovery code")
        claimed = connection.scalar(text("SELECT portal.consume_staff_oidc_exchange(:id,:expires)"),
                                    {"id": UUID(grant["id"]), "expires": datetime.fromtimestamp(grant["exp"], UTC)})
        if not claimed:
            raise auth.unauthorized()
        verified = staff_mfa.verify_login(connection, account.institution_id, account.user_id, factor)
        if verified:
            refresh = secrets.token_urlsafe(32)
            session = connection.scalar(text("""
                INSERT INTO portal.sessions(institution_id,user_id,refresh_digest,expires_at,staff)
                VALUES(:campus,:user_id,:digest,:expires,true) RETURNING id
            """), {"campus": account.institution_id, "user_id": account.user_id, "digest": auth.digest(refresh),
                   "expires": datetime.now(UTC)+auth.SESSION_TTL})
    if not verified:
        raise auth.unauthorized()
    return auth.make_tokens(auth.Identity(account.institution_id, account.user_id, session, staff=True), refresh, secret)
