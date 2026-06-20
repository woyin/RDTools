"""Multi-Factor Authentication (MFA) using TOTP.

Implements Time-based One-Time Password (TOTP) for two-factor authentication.
Uses pyotp library for TOTP generation/verification and qrcode for setup QR codes.
"""

from __future__ import annotations

import base64
import io
import secrets
from datetime import UTC, datetime, timedelta

from jose import JWTError, jwt

from app.core.config import get_settings

settings = get_settings()

# Grace period: allow tokens from previous time window
TOTP_INTERVAL = 30
TOTP_DIGITS = 6
TOTP_ISSUER = "RDTools"


def _get_pyotp():
    """Lazy import pyotp to allow graceful degradation if not installed."""
    try:
        import pyotp
        return pyotp
    except ImportError:
        return None


def generate_mfa_secret() -> str:
    """Generate a random base32-encoded secret for TOTP."""
    pyotp = _get_pyotp()
    if pyotp:
        return pyotp.random_base32()
    # Fallback: generate a 16-byte random secret, base32 encode
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def get_totp_uri(secret: str, username: str) -> str:
    """Generate the otpauth:// URI for QR code scanning."""
    pyotp = _get_pyotp()
    if pyotp:
        totp = pyotp.TOTP(secret)
        return totp.provisioning_uri(name=username, issuer_name=TOTP_ISSUER)
    # Manual URI construction fallback
    return f"otpauth://totp/{TOTP_ISSUER}:{username}?secret={secret}&issuer={TOTP_ISSUER}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_INTERVAL}"


def generate_qr_code_data_uri(uri: str) -> str:
    """Generate a QR code as a data URI (PNG base64).

    Returns a data:image/png;base64,... string suitable for <img src="...">.
    """
    try:
        import qrcode
        img = qrcode.make(uri)
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except ImportError:
        # If qrcode is not installed, return empty string
        return ""


def verify_totp(secret: str, code: str) -> bool:
    """Verify a TOTP code against the secret.

    Allows a window of ±1 interval for clock drift tolerance.
    """
    pyotp = _get_pyotp()
    if pyotp:
        totp = pyotp.TOTP(secret)
        return totp.verify(code, valid_window=1)

    # Fallback: manual TOTP verification using hmac
    import hashlib
    import hmac
    import struct

    code = code.strip()
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return False

    secret_bytes = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    now = int(datetime.now(UTC).timestamp())

    # Check current and ±1 time windows
    for offset in (-1, 0, 1):
        time_step = (now // TOTP_INTERVAL) + offset
        time_bytes = struct.pack(">Q", time_step)
        hmac_hash = hmac.new(secret_bytes, time_bytes, hashlib.sha1).digest()
        offset_byte = hmac_hash[-1] & 0x0F
        truncated = struct.unpack(">I", hmac_hash[offset_byte:offset_byte + 4])[0]
        truncated &= 0x7FFFFFFF
        otp = str(truncated % (10 ** TOTP_DIGITS)).zfill(TOTP_DIGITS)
        if otp == code:
            return True

    return False


def create_pending_token(user_id: str) -> str:
    """Create a short-lived JWT token for MFA pending state.

    This token proves the user passed password auth but hasn't completed MFA yet.
    """
    payload = {
        "sub": user_id,
        "type": "mfa_pending",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    return jwt.encode(payload, settings.auth.jwt_secret, algorithm=settings.auth.jwt_algorithm)


def verify_pending_token(token: str) -> str | None:
    """Verify a pending MFA token and return the user ID.

    Returns None if the token is invalid or expired.
    """
    try:
        payload = jwt.decode(
            token, settings.auth.jwt_secret, algorithms=[settings.auth.jwt_algorithm]
        )
        if payload.get("type") != "mfa_pending":
            return None
        return payload.get("sub")
    except JWTError:
        return None


def is_mfa_available() -> bool:
    """Check if MFA dependencies are installed."""
    return _get_pyotp() is not None
