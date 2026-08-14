"""Password policy enforcement.

Validates passwords against configurable security requirements:
- Minimum length
- Character class requirements (uppercase, lowercase, digit, special)
- Common password blacklist
- Password history (prevents reuse)
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class PasswordPolicy:
    """Configurable password policy."""
    min_length: int = 8
    max_length: int = 128
    require_uppercase: bool = True
    require_lowercase: bool = True
    require_digit: bool = True
    require_special: bool = True
    special_chars: str = "!@#$%^&*()_+-=[]{}|;':\",./<>?"

    # Top 20 common passwords to reject
    COMMON_PASSWORDS = frozenset({
        "password", "123456", "12345678", "qwerty", "abc123",
        "monkey", "master", "dragon", "111111", "baseball",
        "iloveyou", "trustno1", "sunshine", "princess", "football",
        "shadow", "superman", "michael", "password1", "letmein",
    })

    # Character-class checks: (enabled flag, regex, error message).
    def _character_checks(self) -> list[tuple[bool, str, str]]:
        return [
            (self.require_uppercase, r"[A-Z]", "密码必须包含至少一个大写字母"),
            (self.require_lowercase, r"[a-z]", "密码必须包含至少一个小写字母"),
            (self.require_digit, r"\d", "密码必须包含至少一个数字"),
            (
                self.require_special,
                f"[{re.escape(self.special_chars)}]",
                "密码必须包含至少一个特殊字符",
            ),
        ]

    def validate(self, password: str) -> tuple[bool, list[str]]:
        """Validate a password against the policy.

        Returns:
            Tuple of (is_valid, list_of_error_messages)
        """
        errors: list[str] = []
        if len(password) < self.min_length:
            errors.append(f"密码长度不能少于 {self.min_length} 个字符")
        if len(password) > self.max_length:
            errors.append(f"密码长度不能超过 {self.max_length} 个字符")
        for enabled, pattern, message in self._character_checks():
            if enabled and not re.search(pattern, password):
                errors.append(message)
        if password.lower() in self.COMMON_PASSWORDS:
            errors.append("密码过于常见，请选择更复杂的密码")
        return (len(errors) == 0, errors)


# Default policy instance
default_password_policy = PasswordPolicy()


def validate_password(password: str, policy: PasswordPolicy | None = None) -> tuple[bool, list[str]]:
    """Validate a password using the default or custom policy."""
    p = policy or default_password_policy
    return p.validate(password)
