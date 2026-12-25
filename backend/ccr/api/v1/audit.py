
"""Organization-scoped, read-only audit log endpoints."""

import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import AuditLog, Organization, User, UserRole

router = APIRouter(
    prefix="/organizations/{organization_id}/audit-logs",
    tags=["audit logs"],
)

READ_ROLES = (
    UserRole.ADMIN,
    UserRole.ANALYST,
    UserRole.VIEWER,
)

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "passwd",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "secret",
    "client_secret",
    "api_key",
    "apikey",
    "authorization",
    "proxy_authorization",
    "private_key",
    "privatekey",
    "credential",
    "credentials",
    "cookie",
    "set_cookie",
    "session",
    "session_id",
}

SENSITIVE_KEY_PATTERN = re.compile(
    r"(^|_)(password|passwd|token|secret|api_key|apikey|"
    r"authorization|private_key|privatekey|credential|"
    r"cookie|session)(_|$)",
    re.IGNORECASE,
)


def _normalize_key(key: Any) -> str:
    """Normalize snake_case, camelCase and PascalCase keys."""

    if not isinstance(key, str):
        return ""

    # Split acronym boundaries, e.g. JWTSecret -> JWT_Secret.
    key = re.sub(
        r"([A-Z]+)([A-Z][a-z])",
        r"\1_\2",
        key,
    )

    # Split camelCase boundaries, e.g. accessToken -> access_Token.
    key = re.sub(
        r"([a-z0-9])([A-Z])",
        r"\1_\2",
        key,
    )

    return re.sub(
        r"[^a-z0-9]+",
        "_",
        key.strip().lower(),
    ).strip("_")


def _is_sensitive_key(key: Any) -> bool:
    """Detect sensitive fields regardless of casing or separators."""

    normalized = _normalize_key(key)

    if not normalized:
        return False

    if normalized in SENSITIVE_KEYS:
        return True

    return bool(SENSITIVE_KEY_PATTERN.search(normalized))


def _sanitize_data(value: Any) -> Any:
    """Recursively remove sensitive keys from audit data."""

    if isinstance(value, dict):
        return {
            key: _sanitize_data(item)
            for key, item in value.items()
            if not _is_sensitive_key(key)
        }

    if isinstance(value, (list, tuple)):
        return [
            _sanitize_data(item)
            for item in value
        ]

    return value


def _serialize_audit_log(
    event: AuditLog,
    actor_name: str | None = None,
) -> dict:
    """Serialize an audit event without exposing sensitive data."""

    return {
        "id": str(event.id),
        "organization_id": str(event.organization_id),
        "actor_user_id": (
            str(event.actor_user_id)
            if event.actor_user_id is not None
            else None
        ),
        "actor_name": actor_name,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "before_data": _sanitize_data(event.before_data),
        "after_data": _sanitize_data(event.after_data),
        "created_at": event.created_at,
    }


@router.get("")
def list_audit_logs(
    response: Response,
    org: Organization = Depends(
        get_authorized_organization_or_404
    ),
    user: User = Depends(require_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    action: str | None = Query(None, max_length=100),
    entity_type: str | None = Query(None, max_length=50),
    created_from: datetime | None = Query(None),
    created_to: datetime | None = Query(None),
):
    """Return audit events belonging only to the caller's organization."""

    stmt = select(AuditLog).where(
        AuditLog.organization_id == org.id
    )

    if action is not None:
        normalized_action = action.strip()
        if normalized_action:
            stmt = stmt.where(
                AuditLog.action == normalized_action
            )

    if entity_type is not None:
        normalized_entity_type = entity_type.strip()
        if normalized_entity_type:
            stmt = stmt.where(
                AuditLog.entity_type == normalized_entity_type
            )

    if created_from is not None:
        stmt = stmt.where(AuditLog.created_at >= created_from)

    if created_to is not None:
        stmt = stmt.where(AuditLog.created_at < created_to)

    response.headers["X-Total-Count"] = str(
        db.scalar(select(func.count()).select_from(stmt.subquery()))
    )

    stmt = (
        stmt.outerjoin(User, User.id == AuditLog.actor_user_id)
        .add_columns(User.shown_name)
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )

    return [
        _serialize_audit_log(event, actor_name)
        for event, actor_name in db.execute(stmt)
    ]
