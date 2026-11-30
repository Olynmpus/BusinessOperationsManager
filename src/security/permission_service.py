from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.database.models import (
    Permission,
    RolePermission,
    User,
    UserPermission,
    UserRole,
    utc_now,
)


class PermissionDenied(Exception):
    """Raised when a user attempts an unauthorised operation."""


def _normalise_datetime(value: datetime) -> datetime:
    """Make SQLite's potentially naive timestamps comparable in UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_current(expires_at: datetime | None, now: datetime) -> bool:
    """An absent expiry means the grant does not expire."""
    if expires_at is None:
        return True
    return _normalise_datetime(expires_at) > now


def has_permission(
    session: Session,
    user_id: str,
    permission_code: str,
    now: datetime | None = None,
) -> bool:
    """
    Check permission using this precedence:
    1. Active user required.
    2. Active individual override takes precedence.
    3. Otherwise, any active role grant is sufficient.
    4. Default deny.
    """
    current_time = _normalise_datetime(now or utc_now())

    user = session.get(User, user_id)
    if user is None or not user.is_active:
        return False

    permission = session.scalar(
        select(Permission).where(Permission.code == permission_code)
    )
    if permission is None:
        return False

    override = session.get(
        UserPermission,
        (user_id, permission.id),
    )

    if override is not None and _is_current(
        override.expires_at, current_time
    ):
        return override.allowed

    assignments = session.scalars(
        select(UserRole).where(UserRole.user_id == user_id)
    ).all()

    for assignment in assignments:
        if not _is_current(assignment.expires_at, current_time):
            continue

        role_grant = session.get(
            RolePermission,
            (assignment.role_id, permission.id),
        )

        if role_grant is not None:
            return True

    return False


def require_permission(
    session: Session,
    user_id: str,
    permission_code: str,
) -> None:
    """Enforce a permission check by raising an exception on denial."""
    if not has_permission(session, user_id, permission_code):
        raise PermissionDenied(
            f"User is not authorised for: {permission_code}"
        )
