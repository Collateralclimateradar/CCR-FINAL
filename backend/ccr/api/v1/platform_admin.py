
"""Protected endpoints for internal CCR platform administrators."""

from fastapi import APIRouter, Depends

from ccr.api.auth_deps import require_platform_admin
from ccr.models import User

router = APIRouter(
    prefix="/platform-admin",
    tags=["platform-admin"],
)


@router.get("/me")
def read_platform_admin(
    user: User = Depends(require_platform_admin),
):
    """Return the authenticated internal platform administrator."""
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    }
