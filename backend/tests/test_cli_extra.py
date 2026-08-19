"""Extra coverage tests for app.cli (create-admin command + main entry).

All DB access goes through the in-memory aiosqlite ``db_session``; getpass
and (where needed) asyncio.run are faked so no TTY or real work happens.
"""

import asyncio
import getpass
import runpy
import sys
import warnings

import pytest

import app.cli as cli_module


class _SessionCM:
    """Async context manager yielding the test fixture's session."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


def _patch_getpass(monkeypatch, answers):
    it = iter(answers)
    monkeypatch.setattr(cli_module.getpass, "getpass", lambda prompt="": next(it))


@pytest.mark.asyncio
async def test_create_admin_password_mismatch(db_session, monkeypatch, capsys):
    monkeypatch.setattr(cli_module, "async_session", lambda: _SessionCM(db_session))
    _patch_getpass(monkeypatch, ["Str0ng!Passw0rd", "Different!Pass1"])

    result = await cli_module.create_admin("admin1", "admin1@example.test")
    assert result == 2
    assert "Passwords do not match" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_create_admin_rejects_weak_password(db_session, monkeypatch, capsys):
    monkeypatch.setattr(cli_module, "async_session", lambda: _SessionCM(db_session))
    _patch_getpass(monkeypatch, ["weak", "weak"])

    result = await cli_module.create_admin("admin2", "admin2@example.test")
    assert result == 2
    err = capsys.readouterr().err
    assert err  # policy error messages printed


@pytest.mark.asyncio
async def test_create_admin_rejects_duplicate_username(db_session, seed_user, monkeypatch, capsys):
    monkeypatch.setattr(cli_module, "async_session", lambda: _SessionCM(db_session))
    _patch_getpass(monkeypatch, ["Str0ng!Passw0rd", "Str0ng!Passw0rd"])

    result = await cli_module.create_admin(seed_user.username, "fresh@example.test")
    assert result == 1
    assert "already exists" in capsys.readouterr().err


@pytest.mark.asyncio
async def test_create_admin_rejects_duplicate_email(db_session, seed_user, monkeypatch):
    monkeypatch.setattr(cli_module, "async_session", lambda: _SessionCM(db_session))
    _patch_getpass(monkeypatch, ["Str0ng!Passw0rd", "Str0ng!Passw0rd"])

    result = await cli_module.create_admin("brand-new-user", seed_user.email)
    assert result == 1


def test_main_dispatches_to_create_admin(monkeypatch):
    """main() parses argv and awaits create_admin (sync test: asyncio.run
    needs to own the event loop)."""
    calls = []

    async def _fake_create_admin(username, email):
        calls.append((username, email))
        return 0

    monkeypatch.setattr(cli_module, "create_admin", _fake_create_admin)
    monkeypatch.setattr(
        sys,
        "argv",
        ["app.cli", "create-admin", "--username", "adm", "--email", "a@b.test"],
    )
    assert cli_module.main() == 0
    assert calls == [("adm", "a@b.test")]


def test_main_requires_subcommand(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["app.cli"])
    with pytest.raises(SystemExit) as excinfo:
        cli_module.main()
    assert excinfo.value.code == 2


def test_main_guard_runs_when_executed_as_script(monkeypatch):
    """Cover the `if __name__ == "__main__"` guard via runpy without doing
    any real work (getpass + asyncio.run are faked)."""
    monkeypatch.setattr(
        sys,
        "argv",
        ["app.cli", "create-admin", "--username", "u", "--email", "e@x.test"],
    )
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "ignored")

    def _fake_run(coro):
        coro.close()  # never executed; avoid unawaited-coroutine warning
        return 5

    monkeypatch.setattr(asyncio, "run", _fake_run)

    # runpy re-executes a module pytest already imported; that shadowing
    # RuntimeWarning is expected and harmless here.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        with pytest.raises(SystemExit) as excinfo:
            runpy.run_module("app.cli", run_name="__main__")
    assert excinfo.value.code == 5
