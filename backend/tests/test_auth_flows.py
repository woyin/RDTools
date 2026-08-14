"""Auth flow tests: login, MFA lifecycle, password change, OAuth callbacks."""

import json
from types import SimpleNamespace

import pytest
import httpx

from app.auth import router as auth_router
from app.core.mfa import create_pending_token


def _client(app_client):
    transport = httpx.ASGITransport(app=app_client)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ---------------------------------------------------------------- login


@pytest.mark.asyncio
async def test_login_rejects_user_without_password(db_session, app_client, seed_user):
    seed_user.hashed_password = None
    await db_session.flush()
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": seed_user.username, "password": "x"},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_rejects_wrong_password(db_session, app_client, seed_user, monkeypatch):
    seed_user.hashed_password = "stored-hash"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: False)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": seed_user.username, "password": "Wrong1!"},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_rejects_disabled_user(db_session, app_client, seed_user, monkeypatch):
    seed_user.hashed_password = "stored-hash"
    seed_user.is_active = False
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": seed_user.username, "password": "pw"},
        )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_login_success_returns_token(db_session, app_client, seed_user, monkeypatch):
    seed_user.hashed_password = "stored-hash"
    seed_user.must_change_password = True
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": seed_user.username, "password": "pw"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["must_change_password"] is True
    assert body["mfa_required"] is False


@pytest.mark.asyncio
async def test_login_mfa_enabled_returns_pending_token(
    db_session, app_client, seed_user, monkeypatch
):
    seed_user.hashed_password = "stored-hash"
    seed_user.mfa_enabled = True
    seed_user.mfa_secret = "JBSWY3DPEHPK3PXP"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": seed_user.username, "password": "pw"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mfa_required"] is True
    assert body["pending_token"]
    assert body["access_token"] is None


# ---------------------------------------------------------------- mfa/verify


@pytest.mark.asyncio
async def test_mfa_verify_missing_pending_token(app_client):
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/verify", json={"code": "123456"})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_mfa_verify_invalid_token(app_client):
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"code": "123456", "pending_token": "garbage"},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_verify_non_uuid_user(app_client):
    token = create_pending_token("not-a-uuid")
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"code": "123456", "pending_token": token},
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_mfa_verify_user_without_mfa(db_session, app_client, seed_user):
    seed_user.mfa_enabled = False
    seed_user.mfa_secret = None
    await db_session.flush()
    token = create_pending_token(str(seed_user.id))
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"code": "123456", "pending_token": token},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_verify_wrong_code(db_session, app_client, seed_user, monkeypatch):
    seed_user.mfa_enabled = True
    seed_user.mfa_secret = "JBSWY3DPEHPK3PXP"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: False)
    token = create_pending_token(str(seed_user.id))
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"code": "000000", "pending_token": token},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_verify_success(db_session, app_client, seed_user, monkeypatch):
    seed_user.mfa_enabled = True
    seed_user.mfa_secret = "JBSWY3DPEHPK3PXP"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: True)
    token = create_pending_token(str(seed_user.id))
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"code": "123456", "pending_token": token},
        )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


# ---------------------------------------------------------------- register


@pytest.mark.asyncio
async def test_register_rejected_when_disabled(app_client, monkeypatch):
    monkeypatch.setattr(auth_router.settings.auth, "allow_registration", False)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={"username": "someone", "email": "s@example.com", "password": "Secret123!"},
        )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_register_rejects_weak_password(db_session, app_client):
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/register",
            json={"username": "weakling", "email": "w@example.com", "password": "weak"},
        )
    assert resp.status_code == 422


# ---------------------------------------------------------------- mfa management


@pytest.mark.asyncio
async def test_mfa_status(app_client):
    async with _client(app_client) as client:
        resp = await client.get("/api/v1/auth/mfa/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mfa_enabled"] is False
    assert body["mfa_available"] is True


@pytest.mark.asyncio
async def test_mfa_setup_success(app_client):
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/setup")
    assert resp.status_code == 200
    body = resp.json()
    assert body["secret"]
    assert body["uri"].startswith("otpauth://totp/")
    assert body["qr_code_data_uri"].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_mfa_setup_conflict_when_enabled(db_session, app_client, seed_user):
    seed_user.mfa_enabled = True
    await db_session.flush()
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/setup")
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_mfa_setup_unavailable(app_client, monkeypatch):
    monkeypatch.setattr("app.auth.router.is_mfa_available", lambda: False)
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/setup")
    assert resp.status_code == 501


@pytest.mark.asyncio
async def test_mfa_enable_missing_secret(app_client):
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/enable", json={"code": "123456"})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_mfa_enable_conflict_when_enabled(db_session, app_client, seed_user):
    seed_user.mfa_enabled = True
    await db_session.flush()
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/enable", json={"code": "123456", "secret": "S"}
        )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_mfa_enable_wrong_code(app_client, monkeypatch):
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: False)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": "000000", "secret": "JBSWY3DPEHPK3PXP"},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_enable_success(db_session, app_client, seed_user, monkeypatch):
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: True)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/mfa/enable",
            json={"code": "123456", "secret": "JBSWY3DPEHPK3PXP"},
        )
    assert resp.status_code == 200
    assert resp.json()["access_token"]
    assert seed_user.mfa_enabled is True
    assert seed_user.mfa_secret == "JBSWY3DPEHPK3PXP"


@pytest.mark.asyncio
async def test_mfa_disable_conflict_when_not_enabled(app_client):
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/disable", json={"code": "123456"})
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_mfa_disable_wrong_code(db_session, app_client, seed_user, monkeypatch):
    seed_user.mfa_enabled = True
    seed_user.mfa_secret = "JBSWY3DPEHPK3PXP"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: False)
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/disable", json={"code": "000000"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mfa_disable_success(db_session, app_client, seed_user, monkeypatch):
    seed_user.mfa_enabled = True
    seed_user.mfa_secret = "JBSWY3DPEHPK3PXP"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_totp", lambda secret, code: True)
    async with _client(app_client) as client:
        resp = await client.post("/api/v1/auth/mfa/disable", json={"code": "123456"})
    assert resp.status_code == 200
    assert resp.json()["access_token"]
    assert seed_user.mfa_enabled is False
    assert seed_user.mfa_secret is None


# ---------------------------------------------------------------- password change


@pytest.mark.asyncio
async def test_change_password_oauth_user_rejected(app_client):
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Old1!", "new_password": "NewSecret1!"},
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_change_password_wrong_current(db_session, app_client, seed_user, monkeypatch):
    seed_user.hashed_password = "stored-hash"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: False)
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Wrong1!", "new_password": "NewSecret1!"},
        )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_change_password_weak_new_password(
    db_session, app_client, seed_user, monkeypatch
):
    seed_user.hashed_password = "stored-hash"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Old1!", "new_password": "weak"},
        )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_change_password_reuses_history(
    db_session, app_client, seed_user, monkeypatch
):
    seed_user.hashed_password = "stored-hash"
    seed_user.password_history = json.dumps(["stored-hash"])
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    monkeypatch.setattr(
        "app.auth.router.pwd_context", SimpleNamespace(verify=lambda pw, h: True)
    )
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Old1!", "new_password": "NewSecret1!"},
        )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_change_password_success(db_session, app_client, seed_user, monkeypatch):
    seed_user.hashed_password = "stored-hash"
    seed_user.password_history = json.dumps([f"h{i}" for i in range(5)])
    seed_user.must_change_password = True
    epoch_before = seed_user.auth_epoch
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    monkeypatch.setattr(
        "app.auth.router.pwd_context", SimpleNamespace(verify=lambda pw, h: False)
    )
    monkeypatch.setattr(
        "app.auth.router.get_password_hash", lambda pw: f"mock_hash_of_{pw}"
    )
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Old1!", "new_password": "NewSecret1!"},
        )
    assert resp.status_code == 200
    assert resp.json()["access_token"]
    assert seed_user.hashed_password == "mock_hash_of_NewSecret1!"
    assert seed_user.auth_epoch == epoch_before + 1
    assert seed_user.must_change_password is False
    history = json.loads(seed_user.password_history)
    assert len(history) == 5
    assert history[-1] == "mock_hash_of_NewSecret1!"


@pytest.mark.asyncio
async def test_change_password_tolerates_corrupt_history(
    db_session, app_client, seed_user, monkeypatch
):
    seed_user.hashed_password = "stored-hash"
    seed_user.password_history = "not-json"
    await db_session.flush()
    monkeypatch.setattr("app.auth.router.verify_password", lambda pw, h: True)
    monkeypatch.setattr(
        "app.auth.router.get_password_hash", lambda pw: f"mock_hash_of_{pw}"
    )
    async with _client(app_client) as client:
        resp = await client.put(
            "/api/v1/auth/password",
            params={"current_password": "Old1!", "new_password": "NewSecret1!"},
        )
    assert resp.status_code == 200


# ---------------------------------------------------------------- OAuth callbacks


@pytest.fixture
def oauth_helpers_monkeypatched(monkeypatch):
    """Stub the OAuth HTTP exchange; tests override profile per case."""

    async def fake_exchange(**kwargs):
        return {"access_token": "oauth-token"}

    async def fake_profile(token, url):
        return {"mail": "oauth@example.com", "displayName": "OAuth User"}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    return monkeypatch


@pytest.mark.asyncio
async def test_microsoft_callback_success(app_client, oauth_helpers_monkeypatched):
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/microsoft/callback", params={"code": "abc"}
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["user"]["email"] == "oauth@example.com"


@pytest.mark.asyncio
async def test_microsoft_callback_exchange_failure(app_client, monkeypatch):
    async def boom(**kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", boom)
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/microsoft/callback", params={"code": "abc"}
        )
    assert resp.status_code == 502


@pytest.mark.asyncio
async def test_microsoft_callback_no_email(app_client, monkeypatch):
    async def fake_exchange(**kwargs):
        return {"access_token": "t"}

    async def fake_profile(token, url):
        return {}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/microsoft/callback", params={"code": "abc"}
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_github_callback_not_configured(app_client):
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/oauth/github/callback", params={"code": "abc"}
        )
    assert resp.status_code == 501


@pytest.mark.asyncio
async def test_github_callback_success(app_client, monkeypatch):
    monkeypatch.setattr(
        auth_router,
        "settings",
        SimpleNamespace(
            auth=SimpleNamespace(github_client_id="cid", github_client_secret="cs")
        ),
    )

    async def fake_exchange(**kwargs):
        return {"access_token": "t"}

    async def fake_profile(token, url):
        return {"login": "ghuser", "email": "gh@example.com"}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/oauth/github/callback", params={"code": "abc"}
        )
    assert resp.status_code == 200
    assert resp.json()["user"]["email"] == "gh@example.com"


@pytest.mark.asyncio
async def test_github_callback_no_email_falls_back(app_client, monkeypatch):
    monkeypatch.setattr(
        auth_router,
        "settings",
        SimpleNamespace(
            auth=SimpleNamespace(github_client_id="cid", github_client_secret="cs")
        ),
    )

    async def fake_exchange(**kwargs):
        return {"access_token": "t"}

    async def fake_profile(token, url):
        return {"login": "ghuser"}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/oauth/github/callback", params={"code": "abc"}
        )
    assert resp.status_code == 200
    assert resp.json()["user"]["email"] == "ghuser@github.oauth"


@pytest.mark.asyncio
async def test_github_callback_exchange_failure(app_client, monkeypatch):
    monkeypatch.setattr(
        auth_router,
        "settings",
        SimpleNamespace(
            auth=SimpleNamespace(github_client_id="cid", github_client_secret="cs")
        ),
    )

    async def boom(**kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", boom)
    async with _client(app_client) as client:
        resp = await client.get(
            "/api/v1/auth/oauth/github/callback", params={"code": "abc"}
        )
    assert resp.status_code == 502


@pytest.mark.asyncio
async def test_oidc_callback_not_configured(app_client):
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/oauth/oidc/callback", params={"code": "abc"}
        )
    assert resp.status_code == 501


def _oidc_settings():
    return SimpleNamespace(
        auth=SimpleNamespace(
            oidc_client_id="cid",
            oidc_client_secret="cs",
            oidc_token_url="https://oidc.example/token",
            oidc_profile_url="https://oidc.example/me",
        )
    )


@pytest.mark.asyncio
async def test_oidc_callback_success(app_client, monkeypatch):
    monkeypatch.setattr(auth_router, "settings", _oidc_settings())

    async def fake_exchange(**kwargs):
        return {"access_token": "t"}

    async def fake_profile(token, url):
        return {"email": "oidc@example.com", "name": "OIDC User"}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/oauth/oidc/callback", params={"code": "abc"}
        )
    assert resp.status_code == 200
    assert resp.json()["user"]["email"] == "oidc@example.com"


@pytest.mark.asyncio
async def test_oidc_callback_no_email(app_client, monkeypatch):
    monkeypatch.setattr(auth_router, "settings", _oidc_settings())

    async def fake_exchange(**kwargs):
        return {"access_token": "t"}

    async def fake_profile(token, url):
        return {}

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", fake_exchange)
    monkeypatch.setattr("app.auth.router.fetch_user_profile", fake_profile)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/oauth/oidc/callback", params={"code": "abc"}
        )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_oidc_callback_exchange_failure(app_client, monkeypatch):
    monkeypatch.setattr(auth_router, "settings", _oidc_settings())

    async def boom(**kwargs):
        raise RuntimeError("down")

    monkeypatch.setattr("app.auth.router.exchange_code_for_token", boom)
    async with _client(app_client) as client:
        resp = await client.post(
            "/api/v1/auth/oauth/oidc/callback", params={"code": "abc"}
        )
    assert resp.status_code == 502
