"""JR-U09: durable email outbox — local SMTP integration tests.

Covers delivery through a local test SMTP server, retry with backoff,
failure recording, "no synchronous SMTP on the request path" and the
unconfigured short-circuit (no queueing, status endpoint reports 邮件未配置).
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.core.config import EmailConfig, get_settings
from app.models.email_outbox import EmailOutbox, EmailOutboxStatus
from app.models.notification import Notification
from app.models.team import ProjectMember
from app.models.user import User
from app.notifications.email.worker import process_email_outbox


# ---------------------------------------------------------------------------
# Minimal asyncio SMTP server (no aiosmtpd dependency).
# Answers EHLO/MAIL/DATA/QUIT happily; can reject RCPT with 451 to force
# smtplib.SMTPRecipientsRefused (the retry path).
# ---------------------------------------------------------------------------
class _MiniSMTPServer:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.fail_rcpt_left = 0  # reject this many RCPT commands with 451
        self.always_fail = False

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            writer.write(b"220 test.rdtools ESMTP\r\n")
            await writer.drain()
            mail_from: str | None = None
            rcpts: list[str] = []
            while True:
                line = await reader.readline()
                if not line:
                    return
                cmd = line.decode("utf-8", "replace").strip()
                upper = cmd.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    writer.write(b"250-test.rdtools\r\n250 OK\r\n")
                elif upper.startswith("MAIL FROM"):
                    mail_from = cmd.split(":", 1)[1].strip(" <>")
                    rcpts = []
                    writer.write(b"250 OK\r\n")
                elif upper.startswith("RCPT TO"):
                    if self.always_fail or self.fail_rcpt_left > 0:
                        if self.fail_rcpt_left > 0:
                            self.fail_rcpt_left -= 1
                        writer.write(b"451 try later\r\n")
                    else:
                        rcpts.append(cmd.split(":", 1)[1].strip(" <>"))
                        writer.write(b"250 OK\r\n")
                elif upper.startswith("DATA"):
                    if rcpts and (self.always_fail or self.fail_rcpt_left > 0):
                        # Defer the failure until after DATA started; smtplib
                        # raises SMTPDataError for 4xx after the 354 handshake
                        # is bypassed — safer to fail here only if no RCPT
                        # succeeded. Normally RCPT already failed.
                        writer.write(b"451 try later\r\n")
                        await writer.drain()
                        continue
                    writer.write(b"354 end with <CRLF>.<CRLF>\r\n")
                    await writer.drain()
                    body = await reader.readuntil(b"\r\n.\r\n")
                    self.messages.append(
                        {"from": mail_from, "to": list(rcpts), "data": body}
                    )
                    writer.write(b"250 OK\r\n")
                elif upper.startswith("QUIT"):
                    writer.write(b"221 bye\r\n")
                    await writer.drain()
                    return
                elif upper.startswith("RSET"):
                    mail_from = None
                    rcpts = []
                    writer.write(b"250 OK\r\n")
                else:
                    writer.write(b"250 OK\r\n")
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


@pytest_asyncio.fixture
async def smtp_server(monkeypatch):
    import smtplib

    smtp = smtplib.SMTP

    def local_smtp(*args, **kwargs):
        # EHLO identity is fixture data, not the workstation's DNS result.
        # Keep the real SMTP client and local TCP server/protocol coverage.
        kwargs.setdefault("local_hostname", "test.rdtools")
        return smtp(*args, **kwargs)

    monkeypatch.setattr(smtplib, "SMTP", local_smtp)
    server = _MiniSMTPServer()
    tcp = await asyncio.start_server(server._handle, "127.0.0.1", 0)
    server.port = tcp.sockets[0].getsockname()[1]
    yield server
    tcp.close()
    await tcp.wait_closed()


@pytest.fixture
def enable_email(monkeypatch, smtp_server):
    """Point RDTOOLS email config at the local test SMTP server."""
    settings = get_settings()
    monkeypatch.setattr(
        settings,
        "email",
        EmailConfig(
            smtp_host="127.0.0.1",
            smtp_port=smtp_server.port,
            smtp_tls=False,
            smtp_from="rdtools@example.com",
        ),
        raising=True,
    )
    return smtp_server


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest_asyncio.fixture
async def user_b(db_session):
    user = User(
        username=f"user-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
async def member_b(db_session, seed_project, user_b):
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=user_b.id, role="member")
    )
    await db_session.flush()
    return user_b


@pytest.fixture
def client(app_client):
    return app_client


async def _assign_item_to_b(client, seed_project, user_b):
    """Create an item and assign it to user B via the update path.

    The assignment notification (and thus the email enqueue) fires on owner
    change inside update_work_item (JR-U08 contract).
    """
    async with await _client(client) as c:
        created = await c.post(
            "/api/v1/work-items",
            json={
                "title": "邮件发件箱测试事项",
                "type": "task",
                "project_id": str(seed_project.id),
            },
        )
        assert created.status_code == 201, created.text
        item = created.json()
        updated = await c.put(
            f"/api/v1/work-items/{item['id']}",
            json={"owner_id": str(user_b.id), "expected_revision": item["revision"]},
        )
        assert updated.status_code == 200, updated.text
    return updated.json()


async def _outbox_rows(db):
    result = await db.execute(select(EmailOutbox).order_by(EmailOutbox.created_at))
    return list(result.scalars().all())


async def _outbox_count(db) -> int:
    return (
        await db.scalar(select(func.count(EmailOutbox.id))) or 0
    )


class _SharedSessionFactory:
    """Context-manager view of the test session.

    ``process_email_outbox`` does ``async with session_factory() as db``;
    an AsyncSession closes itself on block exit, which would expunge the
    test session's instances. This guard returns the shared session without
    closing it (commit is still the worker's own).
    """

    def __init__(self, session) -> None:
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc_info) -> bool:
        return False


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_smtp_does_not_resolve_machine_hostname(
    db_session, client, seed_project, user_b, member_b, enable_email, monkeypatch
):
    import socket

    def forbidden_lookup(*args, **kwargs):
        raise AssertionError("local SMTP integration must not wait for environmental DNS")

    monkeypatch.setattr(socket, "getfqdn", forbidden_lookup)
    await _assign_item_to_b(client, seed_project, user_b)
    stats = await process_email_outbox(lambda: _SharedSessionFactory(db_session))
    assert stats["sent"] == 1
    assert len(enable_email.messages) == 1


@pytest.mark.asyncio
async def test_assignment_email_delivered_via_local_smtp(
    db_session, client, seed_project, user_b, member_b, enable_email
):
    server = enable_email
    item = await _assign_item_to_b(client, seed_project, user_b)

    # The request only queues; the SMTP server has seen nothing yet.
    assert len(server.messages) == 0
    rows = await _outbox_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == EmailOutboxStatus.pending.value
    assert rows[0].recipient == user_b.email
    assert "指派" in rows[0].subject
    assert item["key"] in rows[0].body_text

    stats = await process_email_outbox(lambda: _SharedSessionFactory(db_session))
    assert stats["sent"] == 1

    await db_session.refresh(rows[0])
    assert rows[0].status == EmailOutboxStatus.sent.value
    assert rows[0].attempts == 1
    assert rows[0].sent_at is not None

    assert len(server.messages) == 1
    message = server.messages[0]
    assert user_b.email in message["to"]
    assert "/browse/" in message["data"].decode("utf-8", "replace")


@pytest.mark.asyncio
async def test_temporary_failure_retries_with_backoff(
    db_session, client, seed_project, user_b, member_b, enable_email
):
    server = enable_email
    server.fail_rcpt_left = 1
    await _assign_item_to_b(client, seed_project, user_b)

    first = await process_email_outbox(lambda: _SharedSessionFactory(db_session))
    assert first["retried"] == 1

    rows = await _outbox_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == EmailOutboxStatus.pending.value
    assert rows[0].attempts == 1
    assert rows[0].last_error
    assert rows[0].next_attempt_at is not None
    # SQLite round-trips datetimes as naive values.
    assert rows[0].next_attempt_at > datetime.now(UTC).replace(tzinfo=None)

    # Before the backoff elapses nothing is picked up.
    too_early = await process_email_outbox(
        lambda: _SharedSessionFactory(db_session),
        now=rows[0].next_attempt_at - timedelta(seconds=1),
    )
    assert too_early["sent"] == 0 and too_early["retried"] == 0

    retried = await process_email_outbox(
        lambda: _SharedSessionFactory(db_session),
        now=rows[0].next_attempt_at + timedelta(seconds=1),
    )
    assert retried["sent"] == 1
    await db_session.refresh(rows[0])
    assert rows[0].attempts == 2
    assert rows[0].status == EmailOutboxStatus.sent.value
    assert len(server.messages) == 1


@pytest.mark.asyncio
async def test_permanent_failure_is_recorded(
    db_session, client, seed_project, user_b, member_b, enable_email
):
    server = enable_email
    server.always_fail = True
    await _assign_item_to_b(client, seed_project, user_b)

    now = datetime.now(UTC)
    stats: dict = {}
    for _ in range(5):
        stats = await process_email_outbox(
            lambda: _SharedSessionFactory(db_session), now=now
        )
        now = now + timedelta(hours=1)

    assert stats["failed"] == 1
    rows = await _outbox_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == EmailOutboxStatus.failed.value
    assert rows[0].attempts == 5
    assert rows[0].last_error
    assert rows[0].sent_at is None
    assert server.messages == []


@pytest.mark.asyncio
async def test_request_path_makes_no_synchronous_smtp_calls(
    db_session, client, seed_project, user_b, member_b, monkeypatch, enable_email
):
    import smtplib

    def _forbidden(*args, **kwargs):
        raise AssertionError("smtplib.SMTP must not run on the request path")

    monkeypatch.setattr(smtplib, "SMTP", _forbidden)

    await _assign_item_to_b(client, seed_project, user_b)

    rows = await _outbox_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == EmailOutboxStatus.pending.value
    # In-app delivery is unaffected.
    notifications = (
        await db_session.execute(
            select(Notification).where(Notification.recipient_id == user_b.id)
        )
    ).scalars().all()
    assert len(notifications) == 1


@pytest.mark.asyncio
async def test_unconfigured_smtp_queues_nothing_and_reports_status(
    db_session, client, seed_project, user_b, member_b
):
    await _assign_item_to_b(client, seed_project, user_b)

    assert await _outbox_count(db_session) == 0
    notifications = (
        await db_session.execute(
            select(Notification).where(Notification.recipient_id == user_b.id)
        )
    ).scalars().all()
    assert len(notifications) == 1  # in-app still works

    async with await _client(client) as c:
        res = await c.get("/api/v1/notifications/email-status")
    assert res.status_code == 200
    payload = res.json()
    assert payload["configured"] is False
    assert payload["message"] == "邮件未配置"


@pytest.mark.asyncio
async def test_email_status_reports_configured_without_secrets(
    db_session, client, enable_email
):
    async with await _client(client) as c:
        res = await c.get("/api/v1/notifications/email-status")
    assert res.status_code == 200
    payload = res.json()
    assert payload["configured"] is True
    assert payload["message"] == "邮件通知已配置"
    assert payload["smtp_host"] == "127.0.0.1"
    assert payload["smtp_from"] == "rdtools@example.com"
    assert "password" not in payload
