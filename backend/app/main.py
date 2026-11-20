"""RDTools API - Main application entry point."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.activity.router import router as activities_router
from app.admin_users.router import router as admin_users_router
from app.attachments.router import router as attachments_router
from app.audit_logs.router import router as audit_logs_router
from app.ai.agents.router import router as ai_agents_router
from app.ai.adoption_feedback import (
    draft_feedback_router as ai_draft_feedback_router,
)
from app.ai.adoption_feedback import (
    schedule_feedback_router as ai_schedule_feedback_router,
)
from app.ai.router import router as ai_router
from app.ai.router import status_router as ai_status_router
from app.ai.providers.base import (
    AIEmptyResponseError,
    AIInvalidResponseError,
    AIUpstreamUnavailableError,
)
from app.ai.status import AiNotConfiguredError
from app.ai_sdlc.router import router as ai_sdlc_router
from app.code_agent.router import router as code_agent_router
from app.delivery.router import router as delivery_publications_router
from app.analytics.router import router as analytics_router
from app.events.router import router as events_router
from app.metrics.router import router as metrics_router
from app.approvals.router import router as approvals_router
from app.automations.router import router as automations_router
from app.auth.router import router as auth_router
from app.ci_integration.router import router as ci_integration_router
from app.comments.router import router as comments_router
from app.components.router import router as components_router
from app.import_export.router import router as import_export_router
from app.versions.router import router as versions_router
from app.security_levels.router import router as security_levels_router
from app.project_templates.router import router as project_templates_router
from app.search.router import router as search_router
from app.watches.router import router as watches_router
from app.core.config import get_settings
from app.core.observability import (
    ExceptionTrackingMiddleware,
    RequestIDMiddleware,
    RequestTimingMiddleware,
    setup_logging,
)
from app.core.observability.db_instrumentation import install_db_instrumentation
from app.core.rate_limit_middleware import RateLimitMiddleware
from app.core.observability.health import check_health
from app.core.observability.metrics import metrics_collector
from app.custom_fields.router import router as custom_fields_router
from app.filters.router import router as filters_router
from app.git.router import router as git_router
from app.git_integration.router import router as git_integration_router
from app.im_integration.router import router as im_integration_router
from app.insights.router import router as insights_router
from app.integrations.router import router as integrations_router
from app.issues.router import router as issues_router
from app.notification_preferences.router import router as notification_preferences_router
from app.notifications.router import router as notifications_router
from app.outbound_webhooks.router import router as outbound_webhooks_router
from app.permissions.router import router as permissions_router
from app.portfolios.router import router as portfolios_router
from app.processes.router import router as processes_router
from app.projects.router import router as projects_router
from app.requirements.router import router as requirements_router
from app.releases.router import router as releases_router
from app.sprints.router import router as sprints_router
from app.teams.router import router as teams_router
from app.test_runs.router import router as test_runs_router
from app.testing.router import router as testing_router
from app.time_logs.router import router as time_logs_router
from app.traceability.router import router as traceability_router
from app.value_maps.router import router as value_maps_router
from app.wiki.router import router as wiki_router
from app.work_items.acceptance_evidence_router import router as work_item_evidence_router
from app.work_items.router import router as work_items_router
from app.work_items.task_book_router import router as work_item_task_book_router
from app.dashboards.router import router as dashboards_router
from app.defect_analysis.router import router as defect_analysis_router
from app.reports.router import router as reports_router
from app.sprint_reports.router import router as sprint_reports_router
from app.workflows.router import router as workflows_router
from app.workspace.router import router as workspace_router
from app.web import SecurityHeadersMiddleware, mount_spa
from app.risks.router import router as risks_router
from app.pm_assessment.router import router as pm_assessment_router
from app.gantt_chart.router import router as gantt_chart_router
from app.lean_kanban.router import router as lean_kanban_router
from app.five_whys.router import router as five_whys_router
from app.features.router import router as features_router

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app import models as _models  # noqa: F401 - register all models
    from app.core.database import init_db, engine

    setup_logging(
        level=settings.observability.log_level,
        json_logs=settings.observability.json_logs,
        service_name=settings.app.name.lower(),
    )

    await init_db()

    install_db_instrumentation(
        engine,
        slow_query_threshold=settings.observability.slow_query_threshold_seconds,
        log_all_queries=settings.observability.log_all_queries,
    )

    logger.info("RDTools API started")

    # JR-U09: drain the durable email outbox in the background (no SMTP on
    # the request path). The loop idles when SMTP is unconfigured.
    from app.core.database import async_session
    from app.notifications.email.worker import email_outbox_loop

    outbox_stop = asyncio.Event()
    outbox_task = asyncio.create_task(
        email_outbox_loop(async_session, stop_event=outbox_stop)
    )

    try:
        yield
    finally:
        outbox_stop.set()
        outbox_task.cancel()
        try:
            await outbox_task
        except (asyncio.CancelledError, Exception):
            pass
        from app.events.redis_notify import close_redis_notify

        await close_redis_notify()
        logger.info("RDTools API shutting down")
        await engine.dispose()


app = FastAPI(
    title="RDTools API",
    description="R&D全流程管控工具后端 API",
    version=settings.app.version,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(
    request, exc: RequestValidationError
) -> JSONResponse:
    """Return stable 422 details without echoing request values.

    Pydantic's error ``input`` can contain NaN/Infinity, which is not valid
    JSON and used to turn an ordinary numeric validation error into a 500.
    Omitting submitted values also avoids reflecting sensitive request data.
    """
    errors = [
        {
            key: value
            for key, value in error.items()
            if key not in {"input", "ctx"}
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})

# --- Trailing-slash normalization ---
# Frontend axios calls /projects (no slash) but routes are registered as
# /projects/ (via APIRouter(prefix=...) + @router.get("/")). FastAPI's default
# redirect_slashes=True returns a 307 whose redirect the browser follows WITHOUT
# the Authorization header, causing a spurious 401 that kicks the user to
# /login. Disable the redirect and instead transparently append a trailing
# slash to collection paths so requests match routes directly (no redirect,
# header preserved). Path-parameter routes (e.g. /projects/{id}) are untouched.
app.router.redirect_slashes = False

from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402


class TrailingSlashMiddleware(BaseHTTPMiddleware):
    """Append a trailing slash to collection paths (no path param after prefix).

    Routes that take a path parameter (e.g. /projects/{id}) already match
    without a trailing slash, so we only rewrite paths that look like a bare
    collection: a single segment under /api/v1 with no further nesting beyond
    an id-free segment. In practice every router uses prefix="/<resource>" and
    registers the collection at "/", so we simply add a slash to any
    /api/v1/<resource> path that has none and has at most one segment."""

    async def dispatch(self, request, call_next):
        scope = request.scope
        path: str = scope.get("path", "")
        # Only touch API paths that have no trailing slash and no further
        # nested id segment beyond the resource (i.e. exactly /api/v1/<res>
        # or /api/v1/<res>?query). Nested paths like /api/v1/projects/{id}
        # or /api/v1/projects/{id}/members are left alone.
        if path.startswith("/api/v1/") and not path.endswith("/"):
            tail = path[len("/api/v1/"):]  # e.g. "projects" or "projects/123/members"
            # Collection = the tail is a single segment (no "/").
            if "/" not in tail:
                new_path = path + "/"
                scope["path"] = new_path
                # raw_path is what Starlette's routing actually matches.
                scope["raw_path"] = new_path.encode("ascii")
        return await call_next(request)


app.add_middleware(TrailingSlashMiddleware)

# --- Observability middleware (order matters: outermost first) ---
app.add_middleware(ExceptionTrackingMiddleware)
app.add_middleware(RequestTimingMiddleware)
app.add_middleware(RequestIDMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(RateLimitMiddleware)
# Outermost layer: security and caching headers the reverse proxy used to add.
app.add_middleware(SecurityHeadersMiddleware)

API_PREFIX = "/api/v1"

app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(admin_users_router, prefix=API_PREFIX)
app.include_router(analytics_router, prefix=API_PREFIX)
app.include_router(approvals_router, prefix=API_PREFIX)
app.include_router(automations_router, prefix=API_PREFIX)
app.include_router(permissions_router, prefix=API_PREFIX)
app.include_router(portfolios_router, prefix=API_PREFIX)
app.include_router(projects_router, prefix=API_PREFIX)
app.include_router(processes_router, prefix=API_PREFIX)
app.include_router(requirements_router, prefix=API_PREFIX)
app.include_router(issues_router, prefix=API_PREFIX)
app.include_router(notifications_router, prefix=API_PREFIX)
app.include_router(testing_router, prefix=API_PREFIX)
app.include_router(test_runs_router, prefix=API_PREFIX)
app.include_router(traceability_router, prefix=API_PREFIX)
app.include_router(value_maps_router, prefix=API_PREFIX)
app.include_router(sprints_router, prefix=API_PREFIX)
app.include_router(releases_router, prefix=API_PREFIX)
app.include_router(ai_router, prefix=API_PREFIX)
app.include_router(ai_status_router, prefix=API_PREFIX)
app.include_router(ai_sdlc_router, prefix=API_PREFIX)
app.include_router(ai_agents_router, prefix=API_PREFIX)
app.include_router(code_agent_router, prefix=API_PREFIX)
app.include_router(delivery_publications_router, prefix=API_PREFIX)
app.include_router(comments_router, prefix=API_PREFIX)
app.include_router(activities_router, prefix=API_PREFIX)
app.include_router(teams_router, prefix=API_PREFIX)
app.include_router(git_router, prefix=API_PREFIX)
app.include_router(insights_router, prefix=API_PREFIX)
app.include_router(metrics_router, prefix=API_PREFIX)
app.include_router(events_router, prefix=API_PREFIX)
app.include_router(wiki_router, prefix=API_PREFIX)
app.include_router(work_items_router, prefix=API_PREFIX)
app.include_router(work_item_task_book_router, prefix=API_PREFIX)
app.include_router(work_item_evidence_router, prefix=API_PREFIX)
app.include_router(ai_draft_feedback_router, prefix=API_PREFIX)
app.include_router(ai_schedule_feedback_router, prefix=API_PREFIX)
app.include_router(workflows_router, prefix=API_PREFIX)
app.include_router(workspace_router, prefix=API_PREFIX)
app.include_router(custom_fields_router, prefix=API_PREFIX)
app.include_router(filters_router, prefix=API_PREFIX)
app.include_router(time_logs_router, prefix=API_PREFIX)
app.include_router(sprint_reports_router, prefix=API_PREFIX)
app.include_router(defect_analysis_router, prefix=API_PREFIX)
app.include_router(dashboards_router, prefix=API_PREFIX)
app.include_router(reports_router, prefix=API_PREFIX)
app.include_router(risks_router, prefix=API_PREFIX)
app.include_router(pm_assessment_router, prefix=API_PREFIX)
app.include_router(gantt_chart_router, prefix=API_PREFIX)
app.include_router(lean_kanban_router, prefix=API_PREFIX)
app.include_router(five_whys_router, prefix=API_PREFIX)
app.include_router(features_router, prefix=API_PREFIX)
app.include_router(integrations_router, prefix=API_PREFIX)
app.include_router(git_integration_router, prefix=API_PREFIX)
app.include_router(ci_integration_router, prefix=API_PREFIX)
app.include_router(im_integration_router, prefix=API_PREFIX)
app.include_router(outbound_webhooks_router, prefix=API_PREFIX)
app.include_router(attachments_router, prefix=API_PREFIX)
app.include_router(notification_preferences_router, prefix=API_PREFIX)
app.include_router(audit_logs_router, prefix=API_PREFIX)
app.include_router(components_router, prefix=API_PREFIX)
app.include_router(search_router, prefix=API_PREFIX)
app.include_router(watches_router, prefix=API_PREFIX)
app.include_router(import_export_router, prefix=API_PREFIX)
app.include_router(versions_router, prefix=API_PREFIX)
app.include_router(security_levels_router, prefix=API_PREFIX)
app.include_router(project_templates_router, prefix=API_PREFIX)


@app.get("/health")
async def health_check():
    """Enhanced health check with database connectivity verification."""
    if settings.observability.health_check_db:
        from app.core.database import async_session
        async with async_session() as session:
            health_data = await check_health(session)
    else:
        health_data = await check_health(None)

    # Add version info
    health_data["version"] = settings.app.version

    return health_data


@app.get("/healthz", include_in_schema=False)
async def container_health():
    """Plain-text liveness probe for container and proxy health checks."""
    return PlainTextResponse("ok\n")


@app.get("/health/version")
async def build_version():
    """Immutable source revision embedded at image build time."""
    import os

    return {"commit": os.environ.get("RDTOOLS_BUILD_COMMIT", "unknown")}


@app.get("/health/liveness")
async def liveness_check():
    """Simple liveness probe for Kubernetes/orchestration."""
    return {"status": "ok"}


@app.get("/health/readiness")
async def readiness_check():
    """Readiness probe that verifies database connectivity."""
    from app.core.database import async_session
    async with async_session() as session:
        health_data = await check_health(session)

    status_code = 200 if health_data["status"] == "ok" else 503
    return JSONResponse(content=health_data, status_code=status_code)


@app.exception_handler(AiNotConfiguredError)
async def _ai_not_configured_handler(request, exc: AiNotConfiguredError):
    return JSONResponse(
        status_code=503,
        content={
            "code": "ai_not_configured",
            "message": "AI 服务未配置：请设置模型 API Key 或启用 ai.stub_responses",
        },
    )


@app.exception_handler(AIEmptyResponseError)
async def _ai_empty_response_handler(request, exc: AIEmptyResponseError):
    return JSONResponse(
        status_code=502,
        content={
            "code": "ai_empty_response",
            "message": "上游 AI 返回了空内容，请重试或检查模型服务",
        },
    )


@app.exception_handler(AIUpstreamUnavailableError)
async def _ai_upstream_unavailable_handler(request, exc: AIUpstreamUnavailableError):
    # R4-T02: after one automatic retry the upstream is still returning a
    # transient 5xx; report it explicitly and leave the caller's input intact.
    return JSONResponse(
        status_code=503,
        content={
            "code": "ai_upstream_unavailable",
            "message": "上游 AI 服务暂时不可用（已自动重试仍未成功），请稍后重试；原始输入已保留。",
        },
    )


@app.exception_handler(AIInvalidResponseError)
async def _ai_invalid_response_handler(request, exc: AIInvalidResponseError):
    # R6-F01: the upstream answered but its payload failed required validation.
    # No template/example draft is persisted; the caller's input is untouched.
    return JSONResponse(
        status_code=502,
        content={
            "code": exc.code,
            "message": exc.message,
            "raw_input_preserved": True,
        },
    )


@app.get("/metrics")
async def metrics_endpoint():
    """Prometheus metrics endpoint.

    Exports all collected metrics in Prometheus text exposition format.
    Can be scraped by Prometheus or viewed directly for debugging.
    """
    if not settings.observability.metrics_enabled:
        return Response(
            content="Metrics collection is disabled",
            status_code=404,
            media_type="text/plain",
        )

    metrics_text = metrics_collector.export_prometheus()
    return Response(
        content=metrics_text,
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


# The SPA mount must stay last: it catches every path the API did not.
mount_spa(app)
