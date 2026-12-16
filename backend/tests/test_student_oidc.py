import base64
import hashlib
import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app
from app.modules import student_oidc
from scripts.seed_students import seed


def test_student_oidc_with_signed_test_provider(monkeypatch):
    issuer = "https://idp.example.test"
    portal = "https://portal.example.test"
    client_id = "synthetic-staff"
    client_secret = secrets.token_urlsafe(32)
    password = secrets.token_urlsafe(24)
    owner = create_engine(os.environ["PORTAL_TEST_OWNER_URL"])
    assert owner.url.database == "student_portal_test"
    north, _, south, _ = seed(owner, "oidc-" + secrets.token_hex(4), password)
    with owner.begin() as connection:
        connection.execute(text("INSERT INTO portal.student_oidc_links VALUES(:campus,:issuer,'staff-subject',:user_id)"),
            {"campus": north.institution_id, "issuer": issuer, "user_id": north.user_id})
    for key, value in {
        "INSTITUTION": north.institution, "ISSUER": issuer, "AUTHORIZATION_URL": issuer + "/authorize",
        "TOKEN_URL": issuer + "/token", "JWKS_URL": issuer + "/jwks",
        "CLIENT_ID": client_id, "CLIENT_SECRET": client_secret, "CALLBACK_URL": portal + student_oidc.CALLBACK,
    }.items():
        monkeypatch.setenv("PORTAL_STUDENT_OIDC_" + key, value)

    provider = FastAPI()
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key()))
    pending = {}
    next_subject = "staff-subject"
    token_case = "valid"

    @provider.get("/authorize")
    def authorize(request: Request):
        query = request.query_params
        assert query["client_id"] == client_id and query["code_challenge_method"] == "S256"
        assert query["redirect_uri"] == portal + student_oidc.CALLBACK
        code = secrets.token_urlsafe(24)
        pending[code] = dict(query)
        return RedirectResponse(query["redirect_uri"] + "?" + urlencode({"code": code, "state": query["state"]}))

    @provider.post("/token")
    async def exchange(request: Request):
        fields = parse_qs((await request.body()).decode())
        query = pending.pop(fields["code"][0])
        assert fields["client_secret"] == [client_secret]
        verifier = fields["code_verifier"][0].encode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=").decode()
        assert challenge == query["code_challenge"]
        now = datetime.now(UTC)
        claims = {"sub": next_subject, "iss": issuer, "aud": client_id, "iat": now,
                  "exp": now + timedelta(minutes=2), "nonce": query["nonce"]}
        if token_case == "expired":
            claims["exp"] = now - timedelta(seconds=1)
        elif token_case == "wrong-nonce":
            claims["nonce"] = "wrong"
        return {"id_token": jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "test-key"})}

    @provider.get("/jwks")
    def jwks():
        return {"keys": [{**public_key, "kid": "test-key", "use": "sig"}]}

    with TestClient(provider, base_url=issuer) as idp:
        def exchange_json(url, fields=None):
            assert url.startswith(issuer + "/")
            response = idp.post(url, content=urlencode(fields)) if fields is not None else idp.get(url)
            return response.raise_for_status().json()

        monkeypatch.setattr(student_oidc, "request_json", exchange_json)
        secret = secrets.token_urlsafe(48)
        app = create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secret, demo_enabled=False)
        begin = "/api/v1/auth/oidc/start"
        finish = "/api/v1/auth/oidc/finish"
        with TestClient(app, base_url=portal, follow_redirects=False) as client:
            def authenticate(browser):
                start = browser.get(begin)
                assert start.status_code == 303 and "HttpOnly" in start.headers["set-cookie"]
                result = idp.get(start.headers["location"], follow_redirects=False)
                location = result.headers["location"]
                assert urlsplit(location).path == student_oidc.CALLBACK
                return location, browser.get(location)

            token_case = "wrong-nonce"
            assert authenticate(client)[1].status_code == 401
            token_case = "expired"
            assert authenticate(client)[1].status_code == 401
            token_case = "valid"
            next_subject = "unknown-subject"
            assert authenticate(client)[1].status_code == 200
            assert client.post(finish, json={}).status_code == 401
            next_subject = "staff-subject"
            location, result = authenticate(client)
            assert result.status_code == 200
            assert client.get(location).status_code == 401
            grant = client.cookies.get(student_oidc.GRANT_COOKIE)
            tokens = client.post(finish, json={}).raise_for_status().json()
            client.cookies.set(student_oidc.GRANT_COOKIE, grant, domain="portal.example.test", path="/")
            assert client.post(finish, json={}).status_code == 401
            headers = {"Authorization": "Bearer " + tokens["access_token"]}
            profile = client.get("/api/v1/me/profile", headers=headers).raise_for_status().json()
            assert profile["id"] == str(north.student_id)
            assert client.get("/api/v1/staff/workspace", headers=headers).status_code == 401
            with owner.begin() as connection:
                connection.execute(text("DELETE FROM portal.student_oidc_links WHERE institution_id=:campus"),
                    {"campus": north.institution_id})
            assert client.get("/api/v1/me/profile", headers=headers).status_code == 401
            assert authenticate(client)[1].status_code == 200
            assert client.post(finish, json={}).status_code == 401
        monkeypatch.setenv("PORTAL_STUDENT_OIDC_INSTITUTION", south.institution)
        other = create_app(os.environ["PORTAL_TEST_RUNTIME_URL"], secret, demo_enabled=False)
        with TestClient(other, base_url=portal, follow_redirects=False) as client:
            assert authenticate(client)[1].status_code == 200
            assert client.post(finish, json={}).status_code == 401
    owner.dispose()
