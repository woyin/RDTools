"""Tests for password policy enforcement."""

import pytest

from app.core.password_policy import (
    PasswordPolicy,
    default_password_policy,
    validate_password,
)


def test_valid_complex_password():
    is_valid, errors = validate_password("Ab1!defgh")
    assert is_valid is True
    assert errors == []


def test_too_short():
    is_valid, errors = validate_password("Ab1!x")
    assert is_valid is False
    assert any("8" in e for e in errors)


def test_too_long():
    is_valid, errors = validate_password("A1!" + "a" * 200)
    assert is_valid is False
    assert any("128" in e for e in errors)


def test_missing_uppercase():
    is_valid, errors = validate_password("ab1!defgh")
    assert is_valid is False
    assert any("大写" in e for e in errors)


def test_missing_lowercase():
    is_valid, errors = validate_password("AB1!DEFGH")
    assert is_valid is False
    assert any("小写" in e for e in errors)


def test_missing_digit():
    is_valid, errors = validate_password("Abc!Defgh")
    assert is_valid is False
    assert any("数字" in e for e in errors)


def test_missing_special():
    is_valid, errors = validate_password("Abc1Defgh")
    assert is_valid is False
    assert any("特殊字符" in e for e in errors)


def test_common_password_rejected_case_insensitive():
    # A relaxed policy that only checks length + common-password blacklist,
    # so the rejection is attributable to the blacklist (case-insensitive).
    policy = PasswordPolicy(
        require_uppercase=False,
        require_lowercase=False,
        require_digit=False,
        require_special=False,
    )
    is_valid, errors = policy.validate("SUPERMAN")
    assert is_valid is False
    assert any("常见" in e for e in errors)


def test_common_password_exact_match():
    is_valid, errors = validate_password("password")
    assert is_valid is False


def test_custom_policy_relaxed():
    policy = PasswordPolicy(
        min_length=4,
        require_uppercase=False,
        require_lowercase=False,
        require_digit=False,
        require_special=False,
    )
    is_valid, errors = policy.validate("abcd")
    assert is_valid is True
    assert errors == []


def test_custom_policy_stricter_special_chars():
    policy = PasswordPolicy(special_chars="@#")
    # '+' is not in the custom special set
    is_valid, errors = policy.validate("Ab1+defgh")
    assert is_valid is False
    assert any("特殊字符" in e for e in errors)
    # '@' is in the custom set
    is_valid, errors = policy.validate("Ab1@defgh")
    assert is_valid is True


def test_default_policy_instance_is_used():
    assert default_password_policy is not None
    assert isinstance(default_password_policy, PasswordPolicy)


def test_validate_accumulates_multiple_errors():
    # Too short AND missing uppercase AND missing special
    is_valid, errors = validate_password("ab1d")
    assert is_valid is False
    assert len(errors) >= 3
