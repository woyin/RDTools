"""CI/CD integration router.

CI/CD webhook handling is done through the integrations webhook receiver.
This module is kept for potential future dedicated endpoints.
"""

from fastapi import APIRouter, Query

router = APIRouter(prefix="/ci-integration", tags=["CI/CD 集成"])
