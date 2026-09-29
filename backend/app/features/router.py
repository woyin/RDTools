"""JR-B01: GET /api/v1/features — which modules the UI should display.

The default navigation focuses on the core modules; optional modules
(insights、repos、traceability、gantt、lean-kanban、ai-agent、ai-sdlc、
five-whys、value-map、pm-assessment、processes、defect-analysis、
custom-dashboard、metrics) stay hidden until an administrator enables them
via RDTOOLS_FEATURES__<NAME>. The backend routes themselves are never
removed — hidden modules return 404 only if actually unmounted elsewhere;
this endpoint only drives UI visibility.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.config import get_settings
from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/features", tags=["模块开关"])

# 开关可控制的模块，与 FeaturesConfig 字段一一对应；核心模块不在其列，
# 始终可见。
ENABLEABLE_MODULES: tuple[str, ...] = (
    "insights",
    "repos",
    "traceability",
    "gantt",
    "lean_kanban",
    "ai_agent",
    "ai_sdlc",
    "five_whys",
    "value_map",
    "pm_assessment",
    "processes",
    "defect_analysis",
    "custom_dashboard",
    "metrics",
)


@router.get("/")
async def list_features(
    current_user: User = Depends(get_current_user),
) -> dict[str, bool]:
    """Return module visibility; values drive both nav filtering and route gates."""
    features = get_settings().features
    return {name: bool(getattr(features, name)) for name in ENABLEABLE_MODULES}
