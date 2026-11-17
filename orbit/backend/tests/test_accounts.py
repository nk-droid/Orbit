import json
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from google.auth.exceptions import TransportError
import pytest

from orbit import accounts
from orbit.main import app


@pytest.fixture
def signed_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    signer = crypt.RSASigner.from_string(private, key_id="orbit-test")

    class CertificateResponse:
        status = 200
        data = json.dumps({"orbit-test": public.decode()}).encode()

    monkeypatch.setattr(accounts, "verification_request", lambda: lambda *args, **kwargs: CertificateResponse())
    now = int(time.time())

    def token(**changes):
        claims = {"sub": "user-one", "email": "one@example.invalid", "name": "One", "email_verified": True,
                  "auth_time": now - 10, "iat": now - 5, "exp": now + 3600,
                  "aud": accounts.project_id(), "iss": f"https://securetoken.google.com/{accounts.project_id()}"}
        claims.update(changes)
        return jwt.encode(signer, claims).decode()

    return token


def test_missing_or_forged_identity_is_rejected():
    client = TestClient(app)
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer forged"}).status_code == 401


def test_verified_identity_comes_from_signed_claims(signed_token):
    response = TestClient(app).get("/api/me?uid=someone-else", headers={"Authorization": f"Bearer {signed_token()}"})
    assert response.status_code == 200
    assert response.json() == {"uid": "user-one", "email": "one@example.invalid", "displayName": "One", "emailVerified": True}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("changes", [
    {"aud": "another-project"}, {"iss": "https://securetoken.google.com/another-project"},
    {"exp": 1}, {"sub": ""}, {"auth_time": 9999999999},
])
def test_wrong_project_expired_and_invalid_claims_are_rejected(signed_token, changes):
    response = TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {signed_token(**changes)}"})
    assert response.status_code == 401


def test_unverified_account_cannot_use_private_api(signed_token):
    response = TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {signed_token(email_verified=False)}"})
    assert response.status_code == 403


def test_altered_signature_is_rejected(signed_token):
    header, payload, signature = signed_token().split(".")
    altered = ("A" if signature[0] != "A" else "B") + signature[1:]
    response = TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {header}.{payload}.{altered}"})
    assert response.status_code == 401


def test_certificate_service_outage_is_not_reported_as_bad_password(signed_token, monkeypatch):
    def unavailable(*args, **kwargs):
        raise TransportError("offline")
    monkeypatch.setattr(accounts, "verification_request", lambda: unavailable)
    response = TestClient(app).get("/api/me", headers={"Authorization": f"Bearer {signed_token()}"})
    assert response.status_code == 503
