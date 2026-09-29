"""Repeatable provider-to-ledger tests for attributable non-streaming calls."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.ai.providers.openai_provider import OpenAIProvider
from app.ai.service import AIService
from app.ai.usage import AIUsageContext
from app.core.config import OpenAIProviderConfig, get_settings
from app.core.database import Base
from app.models.agent_run import AgentRun
from app.models.ai_usage import AIUsageRecord
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.project import Project
from app.models.user import User


class _FakeCompletions:
    def __init__(self, response=None, error: Exception | None = None):
        self._response = response
        self._error = error

    async def create(self, **_kwargs):
        if self._error is not None:
            raise self._error
        return self._response


class _FakeEmbeddings:
    async def create(self, **_kwargs):
        return SimpleNamespace(
            id="provider-embedding-456",
            model="text-embedding-3-small",
            data=[SimpleNamespace(embedding=[0.1, 0.2, 0.3])],
            usage=SimpleNamespace(prompt_tokens=3, total_tokens=3),
        )


class _FakeStreamingCompletions:
    def __init__(self, stream_factory):
        self._stream_factory = stream_factory

    async def create(self, **_kwargs):
        return self._stream_factory()


def _response():
    return SimpleNamespace(
        id="provider-request-123",
        model_extra={},
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"test_cases": []}'))],
        usage=SimpleNamespace(
            prompt_tokens=120,
            completion_tokens=24,
            total_tokens=144,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
    )


@pytest.fixture(autouse=True)
def _embedding_model_configured(monkeypatch):
    """JR-A03: provider embedding requires an operator-configured model."""
    monkeypatch.setattr(get_settings().ai.embedding, "model", "emb-test")


async def _ledger_database(tmp_path, monkeypatch):
    from app.ai import usage as usage_module

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'usage-ledger.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(usage_module, "async_session", sessions)
    return engine, sessions


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_ai_service_persists_usage_in_independent_transaction(
    tmp_path,
    monkeypatch,
):
    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    async with sessions() as db:
        user = User(
            username=f"usage-{uuid.uuid4().hex[:8]}",
            email=f"usage-{uuid.uuid4().hex[:8]}@example.test",
        )
        db.add(user)
        await db.flush()
        project = Project(
            name="Usage attribution",
            key=f"U{uuid.uuid4().hex[:7].upper()}",
            owner_id=user.id,
        )
        db.add(project)
        await db.commit()

        run = AgentRun(
            project_id=project.id,
            user_id=user.id,
            goal="usage attribution test",
            execution_mode="durable",
            status="running",
        )
        db.add(run)
        await db.flush()
        job = ExecutionJob(
            project_id=project.id,
            action="agent_run",
            payload={},
            lineage_status="bound",
            agent_run_id=run.id,
            status="running",
            attempt_count=1,
        )
        db.add(job)
        await db.flush()
        attempt = ExecutionAttempt(
            job_id=job.id,
            attempt=1,
            lease_token=uuid.uuid4(),
            lease_owner="usage-test-worker",
            status="running",
        )
        db.add(attempt)
        await db.commit()

        client = SimpleNamespace(
            chat=SimpleNamespace(completions=_FakeCompletions(response=_response())),
            embeddings=_FakeEmbeddings(),
        )
        provider = OpenAIProvider(
            config=OpenAIProviderConfig(
                api_key="test-only-key",
                api_base="https://api.example.test/v1",
                model="gpt-4o-mini",
            ),
            client=client,
        )
        run_id = run.id
        draft_id = uuid.uuid4()
        service = AIService(
            provider=provider,
            db=db,
            current_user=user,
            usage_context=AIUsageContext(
                project_id=project.id,
                task_type="test_generation",
                run_id=run_id,
                job_id=job.id,
                attempt_id=attempt.id,
                draft_id=draft_id,
                prompt_version="testing.generate_test_cases.v2",
            ),
        )

        result = await service.generate_test_cases("登录需求")
        assert result == {"test_cases": []}
        assert await service.provider.embedding("embedding input") == [0.1, 0.2, 0.3]
        await db.rollback()

    async with sessions() as reader:
        records = list(
            (
                await reader.scalars(
                    select(AIUsageRecord).where(
                        AIUsageRecord.run_id == run_id,
                        AIUsageRecord.task_type == "test_generation",
                    )
                )
            ).all()
        )
        assert len(records) == 2
        chat_record = next(
            row for row in records if row.provider_request_id == "provider-request-123"
        )
        embedding_record = next(
            row for row in records if row.provider_request_id == "provider-embedding-456"
        )
        assert chat_record.project_id == project.id
        assert chat_record.user_id == user.id
        assert chat_record.draft_id == draft_id
        assert chat_record.job_id == job.id
        assert chat_record.attempt_id == attempt.id
        assert chat_record.prompt_tokens == 120
        assert chat_record.completion_tokens == 24
        assert chat_record.total_tokens == 144
        assert chat_record.prompt_version == "testing.generate_test_cases.v2"
        assert chat_record.outcome_status == "success"
        assert chat_record.measurement_status == "measured"
        assert chat_record.cost_usd is not None
        assert embedding_record.prompt_tokens == 3
        assert embedding_record.completion_tokens is None
        assert embedding_record.measurement_status == "tokens_only"
        assert embedding_record.cost_usd is None

    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_provider_timeout_records_unknown_usage_without_failing_the_observer(
    tmp_path,
    monkeypatch,
):
    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    async with sessions() as db:
        user = User(
            username=f"timeout-{uuid.uuid4().hex[:8]}",
            email=f"timeout-{uuid.uuid4().hex[:8]}@example.test",
        )
        db.add(user)
        await db.flush()
        project = Project(
            name="Timeout attribution",
            key=f"T{uuid.uuid4().hex[:7].upper()}",
            owner_id=user.id,
        )
        db.add(project)
        await db.commit()
        provider = OpenAIProvider(
            config=OpenAIProviderConfig(
                api_key="test-only-key",
                api_base="https://api.example.test/v1",
                model="gpt-4o-mini",
            ),
            client=SimpleNamespace(
                chat=SimpleNamespace(
                    completions=_FakeCompletions(error=TimeoutError("upstream timeout"))
                )
            ),
        )
        service = AIService(
            provider=provider,
            db=db,
            current_user=user,
            usage_context=AIUsageContext(
                project_id=project.id,
                task_type="analysis",
            ),
        )

        with pytest.raises(TimeoutError):
            await service.generate_test_cases("需要失败的调用")
        await db.rollback()

    async with sessions() as reader:
        record = await reader.scalar(
            select(AIUsageRecord).where(AIUsageRecord.project_id == project.id)
        )
        assert record is not None
        assert record.outcome_status == "error"
        assert record.prompt_tokens is None
        assert record.completion_tokens is None
        assert record.total_tokens is None
        assert record.cost_usd is None
        assert record.measurement_status == "unknown"

    await engine.dispose()


def _stream_service(db, user, project, stream_factory):
    provider = OpenAIProvider(
        config=OpenAIProviderConfig(
            api_key="test-only-key",
            api_base="https://api.example.test/v1",
            model="gpt-4o-mini",
        ),
        client=SimpleNamespace(
            chat=SimpleNamespace(
                completions=_FakeStreamingCompletions(stream_factory)
            )
        ),
    )
    return AIService(
        provider=provider,
        db=db,
        current_user=user,
        usage_context=AIUsageContext(
            project_id=project.id,
            user_id=user.id,
            task_type="stream_generation",
            prompt_version="testing.stream.v1",
        ),
    )


async def _seed_stream_subject(sessions, prefix: str):
    async with sessions() as db:
        user = User(
            username=f"{prefix}-{uuid.uuid4().hex[:8]}",
            email=f"{prefix}-{uuid.uuid4().hex[:8]}@example.test",
        )
        db.add(user)
        await db.flush()
        project = Project(
            name=f"{prefix} stream attribution",
            key=f"{prefix[:1].upper()}{uuid.uuid4().hex[:7].upper()}",
            owner_id=user.id,
        )
        db.add(project)
        await db.commit()
        return user, project


def _stream_content_chunk(text="visible text"):
    return SimpleNamespace(
        id="stream-request-789",
        choices=[SimpleNamespace(delta=SimpleNamespace(content=text))],
        usage=None,
    )


def _stream_usage_chunk(*, prompt=80, completion=20, total=100):
    return SimpleNamespace(
        id="stream-request-789",
        choices=[],
        usage=SimpleNamespace(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
    )


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_stream_final_usage_is_persisted_once_without_entering_response_text(
    tmp_path,
    monkeypatch,
):
    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    user, project = await _seed_stream_subject(sessions, "stream-success")

    async def stream():
        yield _stream_content_chunk()
        yield _stream_usage_chunk()

    async with sessions() as business_db:
        service = _stream_service(business_db, user, project, stream)
        visible_text = [
            chunk
            async for chunk in service.provider.stream_completion(
                [{"role": "user", "content": "test"}]
            )
        ]
        await business_db.rollback()

    async with sessions() as reader:
        records = list(
            (
                await reader.scalars(
                    select(AIUsageRecord).where(
                        AIUsageRecord.project_id == project.id,
                        AIUsageRecord.task_type == "stream_generation",
                    )
                )
            ).all()
        )
        assert visible_text == ["visible text"]
        assert len(records) == 1
        record = records[0]
        assert record.provider_request_id == "stream-request-789"
        assert record.prompt_tokens == 80
        assert record.completion_tokens == 20
        assert record.total_tokens == 100
        assert record.outcome_status == "success"
        assert record.provider_details == '{"usage_status": "reported"}'

    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_stream_failure_persists_usage_reported_before_network_drop(
    tmp_path,
    monkeypatch,
):
    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    user, project = await _seed_stream_subject(sessions, "stream-failure")

    async def stream():
        yield _stream_content_chunk("partial")
        yield _stream_usage_chunk(prompt=31, completion=4, total=35)
        raise ConnectionError("connection dropped")

    async with sessions() as business_db:
        service = _stream_service(business_db, user, project, stream)
        with pytest.raises(ConnectionError, match="connection dropped"):
            async for _ in service.provider.stream_completion(
                [{"role": "user", "content": "test"}]
            ):
                pass
        await business_db.rollback()

    async with sessions() as reader:
        record = await reader.scalar(
            select(AIUsageRecord).where(AIUsageRecord.project_id == project.id)
        )
        assert record is not None
        assert record.outcome_status == "error"
        assert record.prompt_tokens == 31
        assert record.completion_tokens == 4
        assert record.total_tokens == 35

    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_cancelled_stream_persists_partial_usage_and_incomplete_status(
    tmp_path,
    monkeypatch,
):
    import asyncio

    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    user, project = await _seed_stream_subject(sessions, "stream-cancel")
    usage_received = asyncio.Event()
    wait_for_cancel = asyncio.Event()

    async def stream():
        yield _stream_content_chunk("partial")
        usage_received.set()
        yield _stream_usage_chunk(prompt=9, completion=0, total=9)
        await wait_for_cancel.wait()

    async with sessions() as business_db:
        service = _stream_service(business_db, user, project, stream)

        async def consume():
            return [
                chunk
                async for chunk in service.provider.stream_completion(
                    [{"role": "user", "content": "test"}]
                )
            ]

        task = asyncio.create_task(consume())
        await asyncio.wait_for(usage_received.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await business_db.rollback()

    async with sessions() as reader:
        record = await reader.scalar(
            select(AIUsageRecord).where(AIUsageRecord.project_id == project.id)
        )
        assert record is not None
        assert record.outcome_status == "incomplete"
        assert record.prompt_tokens == 9
        assert record.completion_tokens == 0
        assert record.total_tokens == 9

    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.ai_native_usage
async def test_stream_without_provider_usage_is_recorded_as_unavailable(
    tmp_path,
    monkeypatch,
):
    engine, sessions = await _ledger_database(tmp_path, monkeypatch)
    user, project = await _seed_stream_subject(sessions, "stream-unknown")

    async def stream():
        yield _stream_content_chunk()

    async with sessions() as business_db:
        service = _stream_service(business_db, user, project, stream)
        assert [
            chunk
            async for chunk in service.provider.stream_completion(
                [{"role": "user", "content": "test"}]
            )
        ] == ["visible text"]
        await business_db.rollback()

    async with sessions() as reader:
        record = await reader.scalar(
            select(AIUsageRecord).where(AIUsageRecord.project_id == project.id)
        )
        assert record is not None
        assert record.outcome_status == "success"
        assert record.prompt_tokens is None
        assert record.completion_tokens is None
        assert record.total_tokens is None
        assert record.measurement_status == "unknown"
        assert record.provider_details == '{"usage_status": "unavailable"}'

    await engine.dispose()
