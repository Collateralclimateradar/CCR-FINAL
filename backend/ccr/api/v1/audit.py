
"""Organization-scoped, read-only audit log endpoints."""

import csv
import io
import json
import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ccr.api.auth_deps import require_roles
from ccr.api.deps import get_authorized_organization_or_404
from ccr.db.session import get_db
from ccr.models import AuditLog, Organization, User, UserRole
from ccr.services.audit import record_audit_event
from ccr.services.exposure_report_export import csv_value
from ccr.services.timestamps import as_utc

router = APIRouter(
    prefix="/organizations/{organization_id}/audit-logs",
    tags=["audit logs"],
)

READ_ROLES = (
    UserRole.ADMIN,
    UserRole.ANALYST,
    UserRole.VIEWER,
)

MAX_EXPORT_EVENTS = 50_000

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


def _filtered(
    organization_id: uuid.UUID,
    action: str | None,
    entity_type: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
) -> Select:
    stmt = select(AuditLog).where(
        AuditLog.organization_id == organization_id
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

    return stmt


def _with_names(stmt: Select) -> Select:
    """Add the name of each user, newest event first."""

    return (
        stmt.outerjoin(User, User.id == AuditLog.actor_user_id)
        .add_columns(User.shown_name)
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc(),
        )
    )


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

    stmt = _filtered(org.id, action, entity_type, created_from, created_to)

    response.headers["X-Total-Count"] = str(
        db.scalar(select(func.count()).select_from(stmt.subquery()))
    )

    stmt = _with_names(stmt).limit(limit).offset(offset)

    return [
        _serialize_audit_log(event, actor_name)
        for event, actor_name in db.execute(stmt)
    ]


@router.get("/export", response_class=Response)
def export_audit_logs(
    org: Organization = Depends(get_authorized_organization_or_404),
    user: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
    action: str | None = Query(None, max_length=100),
    created_from: datetime | None = Query(None),
    created_to: datetime | None = Query(None),
):
    """Download the events for auditors. Every download is audited."""

    stmt = _filtered(org.id, action, None, created_from, created_to)
    events = db.execute(_with_names(stmt).limit(MAX_EXPORT_EVENTS + 1)).all()
    if len(events) > MAX_EXPORT_EVENTS:
        # A file that silently misses events would mislead an auditor.
        raise HTTPException(
            status_code=422, detail="Choose a shorter period for this file."
        )

    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "time_utc", "user", "user_id", "action",
        "record_type", "record_id", "before", "after",
    ])
    for event, name in events:
        writer.writerow([csv_value(value) for value in (
            as_utc(event.created_at),
            name,
            str(event.actor_user_id or ""),
            event.action,
            event.entity_type,
            event.entity_id,
            _as_text(event.before_data),
            _as_text(event.after_data),
        )])

    record_audit_event(
        db,
        organization_id=org.id,
        actor_user_id=user.id,
        action="audit_log.exported",
        entity_type="audit_log",
        entity_id=org.id,
        after_data={"event_count": len(events)},
    )
    db.commit()
    return Response(
        # The byte order mark makes Excel read Arabic text correctly.
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="ccr-audit-log.csv"'
        },
    )


def _as_text(data: dict | None) -> str | None:
    if data is None:
        return None
    return json.dumps(_sanitize_data(data), ensure_ascii=False, default=str)
