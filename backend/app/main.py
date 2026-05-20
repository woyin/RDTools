"""RDTools API - Main application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.activity.router import router as activities_router
from app.attachments.router import router as attachments_router
from app.audit_logs.router import router as audit_logs_router
from app.ai.router import router as ai_router
from app.analytics.router import router as analytics_router
from app.approvals.router import router as approvals_router
from app.automations.router import router as automations_router
from app.auth.router import router as auth_router
from app.ci_integration.router import router as ci_integration_router
from app.comments.router import router as comments_router
from app.core.config import get_settings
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
from app.wiki.router import router as wiki_router
from app.work_items.router import router as work_items_router
from app.dashboards.router import router as dashboards_router
from app.defect_analysis.router import router as defect_analysis_router
from app.reports.router import router as reports_router
from app.sprint_reports.router import router as sprint_reports_router
from app.workflows.router import router as workflows_router
from app.risks.router import router as risks_router

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    import app.models  # noqa: F401 - register all models
    from app.core.database import init_db

    await init_db()
    logger.info("RDTools API started")
    yield
    logger.info("RDTools API shutting down")


app = FastAPI(
    title="RDTools API",
    description="R&D全流程管控工具后端 API",
    version=settings.app.version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"

app.include_router(auth_router, prefix=API_PREFIX)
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
app.include_router(sprints_router, prefix=API_PREFIX)
app.include_router(releases_router, prefix=API_PREFIX)
app.include_router(ai_router, prefix=API_PREFIX)
app.include_router(comments_router, prefix=API_PREFIX)
app.include_router(activities_router, prefix=API_PREFIX)
app.include_router(teams_router, prefix=API_PREFIX)
app.include_router(git_router, prefix=API_PREFIX)
app.include_router(insights_router, prefix=API_PREFIX)
app.include_router(wiki_router, prefix=API_PREFIX)
app.include_router(work_items_router, prefix=API_PREFIX)
app.include_router(workflows_router, prefix=API_PREFIX)
app.include_router(custom_fields_router, prefix=API_PREFIX)
app.include_router(filters_router, prefix=API_PREFIX)
app.include_router(time_logs_router, prefix=API_PREFIX)
app.include_router(sprint_reports_router, prefix=API_PREFIX)
app.include_router(defect_analysis_router, prefix=API_PREFIX)
app.include_router(dashboards_router, prefix=API_PREFIX)
app.include_router(reports_router, prefix=API_PREFIX)
app.include_router(risks_router, prefix=API_PREFIX)
app.include_router(integrations_router, prefix=API_PREFIX)
app.include_router(git_integration_router, prefix=API_PREFIX)
app.include_router(ci_integration_router, prefix=API_PREFIX)
app.include_router(im_integration_router, prefix=API_PREFIX)
app.include_router(outbound_webhooks_router, prefix=API_PREFIX)
app.include_router(attachments_router, prefix=API_PREFIX)
app.include_router(notification_preferences_router, prefix=API_PREFIX)
app.include_router(audit_logs_router, prefix=API_PREFIX)


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": settings.app.version}
