"""Tests for MFA (TOTP) core utilities."""

import uuid

import pytest

from app.core import mfa
from app.core.mfa import (
    create_pending_token,
    generate_mfa_secret,
    generate_qr_code_data_uri,
    get_totp_uri,
    is_mfa_available,
    verify_pending_token,
    verify_totp,
)


def test_generate_mfa_secret_returns_base32_string():
    secret = generate_mfa_secret()
    assert isinstance(secret, str)
    assert len(secret) >= 16
    # Base32 alphabet only
    assert set(secret).issubset("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")


def test_generate_secret_is_unique():
    a = generate_mfa_secret()
    b = generate_mfa_secret()
    assert a != b


def test_get_totp_uri_contains_expected_fields():
    uri = get_totp_uri("ABCDEFGHIJKLMNOP", "alice")
    assert uri.startswith("otpauth://totp/")
    assert "alice" in uri
    assert "secret=ABCDEFGHIJKLMNOP" in uri
    assert "issuer=" in uri


def test_generate_qr_code_returns_data_uri():
    uri = get_totp_uri(generate_mfa_secret(), "alice")
    data_uri = generate_qr_code_data_uri(uri)
    assert data_uri.startswith("data:image/png;base64,") or data_uri == ""


def test_verify_totp_roundtrip():
    if not is_mfa_available():
        pytest.skip("pyotp not installed")
    secret = generate_mfa_secret()
    totp = mfa._get_pyotp().TOTP(secret)
    code = totp.now()
    assert verify_totp(secret, code) is True


def test_verify_totp_rejects_wrong_code():
    if not is_mfa_available():
        pytest.skip("pyotp not installed")
    secret = generate_mfa_secret()
    totp = mfa._get_pyotp().TOTP(secret)
    code = totp.now()
    # Flip a digit
    wrong = ("0" if code[0] != "0" else "1") + code[1:]
    assert verify_totp(secret, wrong) is False


def test_verify_totp_accepts_previous_window():
    if not is_mfa_available():
        pytest.skip("pyotp not installed")
    secret = generate_mfa_secret()
    totp = mfa._get_pyotp().TOTP(secret)
    # Generate a code from a previous time window
    import time as _time
    prev = _time.time() - 30
    code = totp.at(prev)
    assert verify_totp(secret, code) is True


def test_verify_totp_rejects_garbage():
    assert verify_totp(generate_mfa_secret(), "notanumber") is False


class TestPendingToken:
    def test_roundtrip(self):
        user_id = str(uuid.uuid4())
        token = create_pending_token(user_id)
        assert verify_pending_token(token) == user_id

    def test_rejects_wrong_type_token(self):
        # Create a normal access-style token with wrong type
        user_id = str(uuid.uuid4())
        from app.core.security import create_access_token
        token = create_access_token({"sub": user_id, "type": "access"})
        # verify_pending_token should reject non-mfa_pending tokens
        assert verify_pending_token(token) is None

    def test_rejects_garbage(self):
        assert verify_pending_token("not.a.jwt") is None
