import jwt
import pytest

from app.core.config import settings
from app.core.roles import normalize_allowed_roles, valid_roles
from app.core.security import (
    create_access_token, decode_access_token, hash_password, verify_password,
)


def test_password_roundtrip():
    h = hash_password("correct horse battery")
    assert verify_password("correct horse battery", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", "not-a-bcrypt-hash")


def test_token_roundtrip():
    token, ttl = create_access_token("user-123")
    assert ttl == settings.jwt_expire_minutes * 60
    assert decode_access_token(token)["sub"] == "user-123"


def test_expired_token_rejected():
    token, _ = create_access_token("user-123", expires_minutes=-1)
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


def test_tampered_or_foreign_token_rejected():
    token, _ = create_access_token("user-123")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(token[:-2] + "xx")
    forged = jwt.encode({"sub": "u", "type": "access", "iat": 0, "exp": 9999999999}, "other" * 10, algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(forged)


def test_alg_none_rejected():
    forged = jwt.encode({"sub": "u", "type": "access", "iat": 0, "exp": 9999999999}, key=None, algorithm="none")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(forged)


def test_normalize_allowed_roles_always_adds_admin():
    assert normalize_allowed_roles(["hr"]) == ["admin", "hr"]
    assert normalize_allowed_roles(["employee", "hr", "hr"]) == ["admin", "employee", "hr"]
    with pytest.raises(ValueError):
        normalize_allowed_roles(["hr", "ceo"])


def test_valid_roles_drops_unknown():
    assert valid_roles(["hr", "root", "hr"]) == ["hr"]
