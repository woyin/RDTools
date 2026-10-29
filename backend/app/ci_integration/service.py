"""CI/CD integration service — GitHub Actions / Jenkins webhook handling."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ci_integration.schemas import BuildStatusEvent, PublicationCheckSummary
from app.models.integration import Integration, IntegrationEvent
from app.models.work_item import WorkItem

from app.core.observability.logging import get_logger
from app.core.outbound_http import validate_outbound_url

logger = get_logger("app.ci_integration")


class CheckRunProvider(Protocol):
    async def get_pull_request_head(
        self,
        *,
        repository_url: str,
        pull_request_number: int,
    ) -> tuple[str, datetime | None]: ...

    async def list_latest_checks(
        self,
        *,
        repository_url: str,
        head_sha: str,
        pull_request_number: int,
    ) -> list[BuildStatusEvent]: ...


class GitHubCheckRunsProvider:
    """Read the authoritative latest check runs for one GitHub PR revision."""

    API_ROOT = "https://api.github.com"
    MAX_PAGES = 10

    def __init__(self, token: str):
        if not token or len(token) > 8192:
            raise ValueError("github_token_invalid")
        self._token = token

    def _repository_path(self, repository_url: str) -> str:
        parsed = urlsplit(repository_url)
        if (
            parsed.hostname is None
            or parsed.hostname.lower() != "github.com"
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("github_repository_host_unsupported")
        segments = [segment for segment in parsed.path.split("/") if segment]
        if segments and segments[-1].endswith(".git"):
            segments[-1] = segments[-1][:-4]
        if len(segments) != 2 or not all(segments):
            raise ValueError("github_repository_url_invalid")
        return "/".join(segments)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def get_pull_request_head(
        self,
        *,
        repository_url: str,
        pull_request_number: int,
    ) -> tuple[str, datetime | None]:
        repository = quote(self._repository_path(repository_url), safe="/")
        url = f"{self.API_ROOT}/repos/{repository}/pulls/{pull_request_number}"
        await validate_outbound_url(url)
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            response = await client.get(url, headers=self._headers())
        if response.status_code != 200:
            raise RuntimeError("github_pull_request_query_failed")
        body = response.json()
        head = body.get("head") if isinstance(body, dict) else None
        sha = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(sha, str) or not sha:
            raise RuntimeError("github_pull_request_head_missing")
        updated_at = body.get("updated_at") if isinstance(body, dict) else None
        observation = BuildStatusEvent(provider_updated_at=updated_at)
        return sha, observation.provider_updated_at

    async def list_latest_checks(
        self,
        *,
        repository_url: str,
        head_sha: str,
        pull_request_number: int,
    ) -> list[BuildStatusEvent]:
        repository = self._repository_path(repository_url)
        encoded_repository = quote(repository, safe="/")
        encoded_sha = quote(head_sha, safe="")
        url = f"{self.API_ROOT}/repos/{encoded_repository}/commits/{encoded_sha}/check-runs"
        await validate_outbound_url(url)
        headers = self._headers()
        events: list[BuildStatusEvent] = []
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            for page in range(1, self.MAX_PAGES + 1):
                response = await client.get(
                    url,
                    headers=headers,
                    params={"filter": "latest", "per_page": 100, "page": page},
                )
                if response.status_code != 200:
                    raise RuntimeError("github_check_query_failed")
                body = response.json()
                if not isinstance(body, dict) or not isinstance(body.get("check_runs"), list):
                    raise RuntimeError("github_check_response_invalid")
                raw_checks = body["check_runs"]
                for check in raw_checks:
                    if not isinstance(check, dict):
                        continue
                    check_id = check.get("id")
                    check_name = check.get("name")
                    check_sha = check.get("head_sha")
                    if not check_id or not check_name or not check_sha:
                        continue
                    check_status = str(check.get("status") or "")
                    conclusion = check.get("conclusion")
                    created_at = check.get("started_at") or check.get("created_at")
                    updated_at = check.get("completed_at") or created_at
                    events.append(
                        BuildStatusEvent(
                            repo=repository,
                            status=str(conclusion or check_status),
                            commit=str(check_sha),
                            build_url=str(check.get("html_url") or ""),
                            check_name=str(check_name),
                            provider_run_id=str(check_id),
                            attempt_number=_positive_int(check.get("run_attempt")) or 1,
                            pull_request_numbers=[pull_request_number],
                            check_status=check_status,
                            conclusion=str(conclusion) if conclusion is not None else None,
                            provider_created_at=created_at,
                            provider_updated_at=updated_at,
                            completed_at=check.get("completed_at"),
                        )
                    )
                if len(raw_checks) < 100:
                    break
        return events


def _positive_int(value: Any) -> int | None:
    try:
        result = int(value)
    except TypeError, ValueError:
        return None
    return result if result > 0 else None


class CIIntegrationService:
    @staticmethod
    def parse_github_actions(payload: dict) -> BuildStatusEvent:
        """Parse a GitHub workflow_run or check_run into a stable check attempt."""
        workflow_run = payload.get("workflow_run")
        if not isinstance(workflow_run, dict):
            workflow_run = {}
        check_run = payload.get("check_run")
        if not isinstance(check_run, dict):
            check_run = {}
        check_suite = check_run.get("check_suite")
        if not isinstance(check_suite, dict):
            check_suite = {}
        repo = payload.get("repository")
        if not isinstance(repo, dict):
            repo = {}

        source = workflow_run or check_run
        status = str(source.get("status") or "")
        conclusion = source.get("conclusion")
        check_status = status.lower()
        completed_raw = source.get("completed_at")
        updated_raw = source.get("updated_at")
        if completed_raw is None and check_status == "completed":
            completed_raw = updated_raw
        pull_requests = workflow_run.get("pull_requests")
        if not isinstance(pull_requests, list):
            pull_requests = check_suite.get("pull_requests")
        if not isinstance(pull_requests, list):
            pull_requests = check_run.get("pull_requests")
        pull_request_numbers = sorted(
            {
                number
                for item in pull_requests or []
                if isinstance(item, dict)
                for raw_number in (item.get("number"),)
                if (number := _positive_int(raw_number)) is not None
            }
        )
        raw_attempt = workflow_run.get("run_attempt")
        attempt_number = _positive_int(raw_attempt) or 1
        return BuildStatusEvent(
            repo=repo.get("full_name", ""),
            branch=source.get("head_branch", ""),
            status=conclusion or status,
            commit=source.get("head_sha", ""),
            build_url=source.get("html_url", ""),
            duration=None,
            check_name=str(source.get("name") or ""),
            provider_run_id=str(source.get("id") or ""),
            attempt_number=attempt_number,
            pull_request_numbers=pull_request_numbers,
            check_status=check_status,
            conclusion=str(conclusion) if conclusion is not None else None,
            provider_created_at=source.get("created_at"),
            provider_updated_at=updated_raw,
            completed_at=completed_raw,
        )

    @staticmethod
    def parse_jenkins(payload: dict) -> BuildStatusEvent:
        """Parse Jenkins build notification into BuildStatusEvent."""
        build = payload.get("build", {})
        scm = build.get("scm", {})
        return BuildStatusEvent(
            repo=scm.get("url", payload.get("repository", {}).get("url", "")),
            branch=scm.get("branch", ""),
            status=build.get("status", payload.get("build", {}).get("phase", "")),
            commit=scm.get("commit", ""),
            build_url=build.get("full_url", payload.get("build", {}).get("url", "")),
            duration=build.get("duration"),
        )

    async def handle_build_event(
        self,
        db: AsyncSession,
        integration_id: str,
        build_event: BuildStatusEvent,
        *,
        integration: Integration | None = None,
        delivery_id: str | None = None,
    ) -> dict:
        """Record the provider event and bind managed PR checks to their ledger."""
        event = IntegrationEvent(
            integration_id=integration_id,
            event_type="build_completed",
            external_id=build_event.provider_run_id or build_event.commit,
            payload=build_event.model_dump_json(),
            processed=True,
            result=json.dumps(build_event.model_dump(mode="json")),
        )
        db.add(event)
        await db.flush()

        resolved_integration = integration
        if resolved_integration is None:
            try:
                resolved_integration = await db.get(Integration, uuid.UUID(integration_id))
            except ValueError:
                resolved_integration = None

        attempts = []
        if (
            resolved_integration is not None
            and delivery_id
            and build_event.check_name
            and build_event.pull_request_numbers
        ):
            from app.delivery.verification import record_provider_check_event

            attempts = await record_provider_check_event(
                db,
                integration=resolved_integration,
                event=build_event,
                delivery_id=delivery_id,
            )

        created_issue_id = None
        if resolved_integration is not None and attempts:
            from app.models.delivery_publication import DeliveryPublicationIntent

            publication_id = attempts[0].publication_intent_id
            publication = (
                await db.get(DeliveryPublicationIntent, publication_id) if publication_id else None
            )
            if publication is not None:
                source_key = (
                    f"ci:{publication.id}:{uuid.uuid5(publication.id, attempts[0].check_name).hex}"
                )
                # JR-M06: CI 失败单现在是 type=bug 的工作事项，按
                # source_key 在 work_items 上查重。
                issue = await db.scalar(select(WorkItem).where(WorkItem.source_key == source_key))
                created_issue_id = str(issue.id) if issue else None

        return {
            "build_status": build_event.status,
            "commit": build_event.commit,
            "issue_created": created_issue_id,
        }

    async def handle_provider_check_event(
        self,
        db: AsyncSession,
        integration: Integration,
        *,
        event_type: str,
        payload: dict,
        delivery_id: str,
    ) -> dict:
        """Normalize a real GitHub check webhook and persist its exact attempt."""
        if event_type not in {"workflow_run", "check_run"}:
            raise ValueError("ci_check_event_type_invalid")
        event = self.parse_github_actions(payload)
        return await self.handle_build_event(
            db,
            str(integration.id),
            event,
            integration=integration,
            delivery_id=delivery_id,
        )


async def reconcile_publication_checks(
    db: AsyncSession,
    publication_id: uuid.UUID,
    *,
    provider: CheckRunProvider | None = None,
) -> PublicationCheckSummary:
    """Refresh missing/outdated webhook evidence from GitHub's latest checks."""
    from app.delivery.verification import summarize_publication_checks

    publication, integration, repository = await _publication_checks_context(
        db, publication_id
    )
    pull_request_number, provider = _publication_check_provider(
        publication, integration, provider
    )
    checks = await _fetch_latest_checks(
        publication, repository, provider, pull_request_number
    )
    if checks is None:
        return await summarize_publication_checks(db, publication.id)
    await _record_latest_checks(
        db, publication, integration, pull_request_number, checks
    )
    return await summarize_publication_checks(db, publication.id)


async def _publication_checks_context(
    db: AsyncSession, publication_id: uuid.UUID
) -> tuple[Any, Any, Any]:
    """Load the publication intent, its repository, and its CI integration."""
    from fastapi import HTTPException

    from app.delivery.verification import _find_ci_integration
    from app.models.delivery_publication import DeliveryPublicationIntent
    from app.models.repository import Repository

    publication = await db.get(DeliveryPublicationIntent, publication_id)
    if publication is None:
        raise HTTPException(status_code=404, detail="发布意图不存在")
    repository = await db.get(Repository, publication.repository_id)
    if repository is None:
        raise HTTPException(status_code=409, detail="发布意图仓库不存在")
    integration = await _find_ci_integration(db, publication, repository)
    if integration is None:
        raise HTTPException(status_code=409, detail="未配置对应仓库的 GitHub CI 集成")
    return publication, integration, repository


def _publication_check_provider(
    publication: Any, integration: Any, provider: CheckRunProvider | None
) -> tuple[int, CheckRunProvider]:
    """Validate the CI configuration and return the PR number plus a provider."""
    from fastapi import HTTPException

    from app.delivery.verification import _publication_pr_number, required_check_names

    try:
        names = required_check_names(integration)
        config = json.loads(integration.config or "{}")
    except ValueError, json.JSONDecodeError, TypeError:
        raise HTTPException(status_code=409, detail="CI required_checks 配置无效") from None
    if not names:
        raise HTTPException(status_code=409, detail="没有配置 required_checks")
    pull_request_number = _publication_pr_number(publication)
    if not pull_request_number or not publication.head_revision:
        raise HTTPException(status_code=409, detail="发布回执缺少 PR 编号或 head SHA")
    if provider is not None:
        return pull_request_number, provider
    token = config.get("token") or config.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise HTTPException(status_code=409, detail="GitHub CI 集成缺少只读查询令牌")
    return pull_request_number, GitHubCheckRunsProvider(token)


async def _fetch_latest_checks(
    publication: Any,
    repository: Any,
    provider: CheckRunProvider,
    pull_request_number: int,
) -> list[BuildStatusEvent] | None:
    """Read the current head and its checks; None when the head moved on."""
    from fastapi import HTTPException

    from app.delivery.verification import _provider_time

    try:
        current_head_sha, provider_updated_at = await provider.get_pull_request_head(
            repository_url=repository.url,
            pull_request_number=pull_request_number,
        )
        publication.provider_head_sha = current_head_sha.lower()
        publication.provider_head_observed_at = _provider_time(
            provider_updated_at
        ) or datetime.now(UTC).replace(tzinfo=None)
        if publication.provider_head_sha != publication.head_revision.lower():
            return None
        return await provider.list_latest_checks(
            repository_url=repository.url,
            head_sha=publication.head_revision,
            pull_request_number=pull_request_number,
        )
    except (ValueError, RuntimeError, httpx.HTTPError) as exc:
        logger.warning("GitHub check reconciliation failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="GitHub required check 查询失败") from None


async def _record_latest_checks(
    db: AsyncSession,
    publication: Any,
    integration: Any,
    pull_request_number: int,
    checks: list[BuildStatusEvent],
) -> None:
    """Persist provider checks whose commit matches the published revision."""
    from app.delivery.verification import record_provider_check_event

    for check in checks:
        if check.commit.lower() != publication.head_revision.lower():
            continue
        check.pull_request_numbers = [pull_request_number]
        attempt_key = uuid.uuid5(
            publication.id,
            f"{check.provider_run_id}:{check.attempt_number}",
        ).hex
        await record_provider_check_event(
            db,
            integration=integration,
            event=check,
            delivery_id=f"reconcile:{attempt_key}",
        )
