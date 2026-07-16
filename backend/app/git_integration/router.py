"""Git integration router.

Git webhook handling is done through the integrations webhook receiver.
This module is kept for potential future dedicated endpoints.
"""

from fastapi import APIRouter, Query

router = APIRouter(prefix="/git-integration", tags=["Git 集成"])
