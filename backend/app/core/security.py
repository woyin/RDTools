"""Security utilities: JWT tokens and password hashing."""

from datetime import UTC, datetime, timedelta
import hashlib

import bcrypt

from jose import JWTError, jwt
from pydantic import BaseModel

from app.core.config import get_settings

settings = get_settings()

class _PasswordContext:
    """bcrypt wrapper with SHA-256 prehash and legacy bcrypt verification."""

    _PREFIX = "$rdtools$"

    @staticmethod
    def _digest(password: str) -> bytes:
        # Prehash so passwords longer than bcrypt's 72-byte input limit are
        # handled deterministically instead of being silently truncated.
        return hashlib.sha256(password.encode("utf-8")).digest()

    def hash(self, password: str) -> str:
        hashed = bcrypt.hashpw(self._digest(password), bcrypt.gensalt()).decode("ascii")
        return self._PREFIX + hashed

    def verify(self, password: str, hashed_password: str) -> bool:
        try:
            if hashed_password.startswith(self._PREFIX):
                stored = hashed_password[len(self._PREFIX):].encode("ascii")
                return bcrypt.checkpw(self._digest(password), stored)
            # Backward compatibility for existing Passlib/raw bcrypt hashes.
            return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("ascii"))
        except (ValueError, TypeError, UnicodeError):
            return False


pwd_context = _PasswordContext()


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    sub: str | None = None
    ver: int | None = None


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=settings.auth.jwt_expire_minutes)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(
        to_encode, settings.auth.jwt_secret, algorithm=settings.auth.jwt_algorithm
    )


def verify_token(token: str) -> TokenData:
    try:
        payload = jwt.decode(
            token, settings.auth.jwt_secret, algorithms=[settings.auth.jwt_algorithm]
        )
        sub: str | None = payload.get("sub")
        if sub is None:
            raise JWTError("Token missing subject")
        return TokenData(sub=sub, ver=payload.get("ver"))
    except JWTError:
        raise


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)
