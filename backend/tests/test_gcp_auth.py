import json
import time

import jwt
import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402

from app.services.gcp_auth import SCOPE, ServiceAccountTokens, TokenError  # noqa: E402


def make_account(project="proj-1"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode()
    public_pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    info = {"client_email": f"sa@{project}.iam.gserviceaccount.com", "private_key": private_pem,
            "token_uri": "https://oauth2.googleapis.com/token", "project_id": project}
    return info, public_pem


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code, self._payload = status, payload

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, status=200, payload=None):
        self.calls, self.status = [], status
        self.payload = payload if payload is not None else {"access_token": "tok-1", "expires_in": 3600}

    async def post(self, url, data=None):
        self.calls.append((url, data))
        return FakeResponse(self.status, self.payload)


async def test_signed_assertion_is_exchanged_for_a_token_and_cached():
    info, public_pem = make_account()
    http = FakeHttp()
    tokens = ServiceAccountTokens(http, info)
    assert await tokens.get() == "tok-1"
    assert await tokens.get() == "tok-1"
    assert len(http.calls) == 1                                  # second call served from the cache

    url, data = http.calls[0]
    assert url == info["token_uri"]
    assert data["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    claims = jwt.decode(data["assertion"], public_pem, algorithms=["RS256"], audience=info["token_uri"])
    assert claims["iss"] == info["client_email"] and claims["scope"] == SCOPE
    assert claims["exp"] - claims["iat"] == 3600


async def test_token_is_refreshed_shortly_before_it_expires():
    info, _ = make_account()
    http = FakeHttp()
    tokens = ServiceAccountTokens(http, info)
    await tokens.get()
    tokens._expires = time.time() + 30                           # less than the 60 s safety margin
    await tokens.get()
    assert len(http.calls) == 2


async def test_token_endpoint_error_is_reported_without_secrets():
    info, _ = make_account()
    http = FakeHttp(400, {"error": "invalid_grant", "error_description": "Invalid JWT Signature."})
    with pytest.raises(TokenError) as exc:
        await ServiceAccountTokens(http, info).get()
    assert "Invalid JWT Signature" in str(exc.value)
    assert info["private_key"][:40] not in str(exc.value)


def test_incomplete_service_account_json_is_rejected():
    info, _ = make_account()
    del info["private_key"]
    with pytest.raises(ValueError, match="private_key"):
        ServiceAccountTokens(FakeHttp(), info)


def test_from_file_reads_the_project_id(tmp_path):
    info, _ = make_account("my-project")
    path = tmp_path / "sa.json"
    path.write_text(json.dumps(info), encoding="utf-8")
    assert ServiceAccountTokens.from_file(FakeHttp(), str(path)).project_id == "my-project"
