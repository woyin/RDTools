"""Unit tests for auth helpers, MFA fallbacks, and password policy edge cases."""

import base64
import sys
from datetime import UTC, datetime, timedelta

import pytest
from jose import jwt

from app.auth.oauth_helpers import (
    exchange_code_for_token,
    fetch_user_profile,
    generate_jwt_for_user,
    match_or_create_user,
)
from app.core.config import get_settings
from app.core import mfa as mfa_mod
from app.core.password_policy import validate_password


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _FakeHTTPClient:
    """Stands in for httpx.AsyncClient without touching the network."""

    last_post = None
    last_get = None

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, data=None, headers=None):
        _FakeHTTPClient.last_post = (url, data)
        return _FakeResponse({"access_token": "tok123"})

    async def get(self, url, headers=None):
        _FakeHTTPClient.last_get = (url, headers)
        return _FakeResponse({"mail": "profile@example.com"})


@pytest.fixture
def fake_http(monkeypatch):
    async def noop_validate(url):
        return None

    monkeypatch.setattr("app.auth.oauth_helpers.httpx.AsyncClient", _FakeHTTPClient)
    monkeypatch.setattr("app.auth.oauth_helpers.validate_outbound_url", noop_validate)


@pytest.mark.asyncio
async def test_exchange_code_for_token(fake_http):
    token = await exchange_code_for_token(
        code="abc",
        redirect_uri="https://app/cb",
        token_url="https://provider.example/token",
        client_id="cid",
        client_secret="cs",
    )
    assert token == "tok123"
    url, data = _FakeHTTPClient.last_post
    assert url == "https://provider.example/token"
    assert data["grant_type"] == "authorization_code"
    assert data["code"] == "abc"


@pytest.mark.asyncio
async def test_fetch_user_profile(fake_http):
    profile = await fetch_user_profile("tok123", "https://provider.example/me")
    assert profile == {"mail": "profile@example.com"}
    url, headers = _FakeHTTPClient.last_get
    assert headers["Authorization"] == "Bearer tok123"


@pytest.mark.asyncio
async def test_match_or_create_user_returns_existing(db_session, seed_user):
    user = await match_or_create_user(
        db_session, email=seed_user.email, username="anything", provider="microsoft"
    )
    assert user.id == seed_user.id


@pytest.mark.asyncio
async def test_match_or_create_user_dedupes_username(db_session, seed_user):
    # seed_user's username is taken; new email forces a suffixed username
    user = await match_or_create_user(
        db_session,
        email="brand-new@example.com",
        username=seed_user.username,
        provider="github",
    )
    assert user.username == f"{seed_user.username}_1"
    assert user.external_id.startswith("github:")

    # _1 was taken by the user created above — next user gets _2
    user2 = await match_or_create_user(
        db_session, email="another@example.com", username=seed_user.username, provider="oidc"
    )
    assert user2.username == f"{seed_user.username}_2"


def test_generate_jwt_for_user(seed_user):
    token = generate_jwt_for_user(seed_user)
    settings = get_settings()
    payload = jwt.decode(
        token, settings.auth.jwt_secret, algorithms=[settings.auth.jwt_algorithm]
    )
    assert payload["sub"] == str(seed_user.id)


# ---------------------------------------------------------------- MFA fallbacks


@pytest.mark.asyncio
async def test_mfa_fallbacks_without_pyotp(db_session, seed_user, monkeypatch):
    """Exercise the hmac-based fallbacks used when pyotp is missing."""
    monkeypatch.setattr(mfa_mod, "_get_pyotp", lambda: None)

    secret = mfa_mod.generate_mfa_secret()
    base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))  # must be valid base32

    uri = mfa_mod.get_totp_uri(secret, seed_user.username)
    assert uri.startswith("otpauth://totp/")
    assert f"secret={secret}" in uri

    # compute a real TOTP code and verify it through the manual implementation
    import hashlib
    import hmac
    import struct

    secret_bytes = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    step = int(datetime.now(UTC).timestamp()) // mfa_mod.TOTP_INTERVAL
    digest = hmac.new(secret_bytes, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    truncated = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    code = str(truncated % 10**6).zfill(6)

    assert mfa_mod.verify_totp(secret, code) is True
    assert mfa_mod.verify_totp(secret, "000000") is False
    assert mfa_mod.verify_totp(secret, "short") is False  # wrong length rejected


def test_qr_code_missing_library(monkeypatch):
    monkeypatch.setitem(sys.modules, "qrcode", None)
    assert mfa_mod.generate_qr_code_data_uri("otpauth://totp/x") == ""


def test_verify_pending_token_wrong_type():
    settings = get_settings()
    token = jwt.encode(
        {
            "sub": "user-1",
            "type": "access",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        settings.auth.jwt_secret,
        algorithm=settings.auth.jwt_algorithm,
    )
    assert mfa_mod.verify_pending_token(token) is None


# ---------------------------------------------------------------- password policy


def test_policy_rejects_too_long():
    ok, errors = validate_password("Aa1!" * 40)  # 160 chars > max 128
    assert not ok
    assert any("超过" in e for e in errors)


def test_policy_rejects_missing_lowercase():
    ok, errors = validate_password("ABCDEFG1!")
    assert not ok
    assert any("小写" in e for e in errors)


def test_policy_rejects_common_password():
    ok, errors = validate_password("PASSWORD")  # lowercased hits blacklist
    assert not ok
    assert any("常见" in e for e in errors)
