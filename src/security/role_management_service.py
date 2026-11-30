from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from src.database.models import (
    Permission,
    Role,
    RolePermission,
    User,
    UserPermission,
    UserRole,
    utc_now,
)
from src.security.audit_service import record_audit_event
from src.security.bootstrap_service import ADMIN_ROLE_NAME
from src.security.permission_service import require_permission


def _normalise_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _acquire_write_lock(session: Session, actor_user_id: str) -> None:
    """Serialise security-sensitive changes using SQLite's writer lock."""
    if session.get_bind().dialect.name != "sqlite":
        raise RuntimeError("Role management currently requires SQLite.")

    session.execute(
        update(User)
        .where(User.id == actor_user_id)
        .values(is_active=User.is_active)
    )


def _authorise(session: Session, actor_user_id: str) -> None:
    _acquire_write_lock(session, actor_user_id)
    require_permission(session, actor_user_id, "security.manage")


def _get_user(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise ValueError("User account was not found.")
    return user


def _get_role(session: Session, role_id: str) -> Role:
    role = session.get(Role, role_id)
    if role is None:
        raise ValueError("Role was not found.")
    return role


def _get_permission(session: Session, permission_code: str) -> Permission:
    if not isinstance(permission_code, str) or not permission_code.strip():
        raise ValueError("Permission code must be provided.")

    permission = session.scalar(
        select(Permission).where(
            Permission.code == permission_code.strip()
        )
    )
    if permission is None:
        raise ValueError("Permission code does not exist.")

    return permission


def _validate_expiry(
    expires_at: datetime | None,
    now: datetime,
) -> datetime | None:
    if expires_at is None:
        return None

    if not isinstance(expires_at, datetime):
        raise ValueError("Expiry must be a datetime or None.")

    expiry = _normalise_datetime(expires_at)
    if expiry <= now:
        raise ValueError("Expiry must be in the future.")

    return expiry


def _validate_role_details(
    name: str,
    description: str,
) -> tuple[str, str]:
    if not isinstance(name, str):
        raise ValueError("Role name must be text.")

    if not isinstance(description, str):
        raise ValueError("Role description must be text.")

    name = name.strip()
    description = description.strip()

    if not 3 <= len(name) <= 100:
        raise ValueError("Role name must be between 3 and 100 characters.")

    if not description or len(description) > 255:
        raise ValueError(
            "Role description must be between 1 and 255 characters."
        )

    if name.casefold() == ADMIN_ROLE_NAME.casefold():
        raise ValueError("The Administrator role name is reserved.")

    return name, description


def _active_administrator_count(
    session: Session,
    now: datetime,
) -> int:
    return len(
        session.scalars(
            select(User.id)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                User.is_active.is_(True),
                Role.name == ADMIN_ROLE_NAME,
                or_(
                    UserRole.expires_at.is_(None),
                    UserRole.expires_at > now,
                ),
            )
            .distinct()
        ).all()
    )


def create_role(
    session: Session,
    actor_user_id: str,
    name: str,
    description: str,
) -> Role:
    """Create a custom role without automatically granting permissions."""
    _authorise(session, actor_user_id)

    name, description = _validate_role_details(name, description)

    existing = session.scalar(
        select(Role).where(Role.name.ilike(name))
    )
    if existing is not None:
        raise ValueError("A role with that name already exists.")

    role = Role(
        name=name,
        description=description,
        is_system_role=False,
    )
    session.add(role)
    session.flush()

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type="roles.created",
        entity_type="role",
        entity_id=role.id,
        details={"name": role.name},
    )
    return role


def update_role(
    session: Session,
    actor_user_id: str,
    role_id: str,
    name: str | None = None,
    description: str | None = None,
) -> Role:
    """Update a custom role. System roles cannot be modified."""
    _authorise(session, actor_user_id)
    role = _get_role(session, role_id)

    if role.is_system_role:
        raise ValueError("System roles cannot be modified.")

    if name is None and description is None:
        raise ValueError("At least one role detail must be provided.")

    changes = {}

    if name is not None:
        if not isinstance(name, str):
            raise ValueError("Role name must be text.")

        new_name = name.strip()
        if not 3 <= len(new_name) <= 100:
            raise ValueError(
                "Role name must be between 3 and 100 characters."
            )

        if new_name.casefold() == ADMIN_ROLE_NAME.casefold():
            raise ValueError("The Administrator role name is reserved.")

        duplicate = session.scalar(
            select(Role).where(
                Role.name.ilike(new_name),
                Role.id != role_id,
            )
        )
        if duplicate is not None:
            raise ValueError("A role with that name already exists.")

        if role.name != new_name:
            changes["name"] = {"old": role.name, "new": new_name}
            role.name = new_name

    if description is not None:
        if not isinstance(description, str):
            raise ValueError("Role description must be text.")

        new_description = description.strip()
        if not new_description or len(new_description) > 255:
            raise ValueError(
                "Role description must be between 1 and 255 characters."
            )

        if role.description != new_description:
            changes["description"] = {
                "old": role.description,
                "new": new_description,
            }
            role.description = new_description

    if changes:
        record_audit_event(
            session=session,
            actor_user_id=actor_user_id,
            event_type="roles.updated",
            entity_type="role",
            entity_id=role.id,
            details=changes,
        )

    return role


def assign_role(
    session: Session,
    actor_user_id: str,
    user_id: str,
    role_id: str,
    expires_at: datetime | None = None,
) -> UserRole:
    """Assign a role to a user, optionally with a future expiry."""
    _authorise(session, actor_user_id)

    user = _get_user(session, user_id)
    role = _get_role(session, role_id)
    now = _normalise_datetime(utc_now())
    expiry = _validate_expiry(expires_at, now)

    if role.name == ADMIN_ROLE_NAME and expiry is not None:
        raise ValueError(
            "Administrator assignments cannot have an expiry."
        )

    assignment = session.get(UserRole, (user_id, role_id))

    if assignment is None:
        assignment = UserRole(
            user_id=user.id,
            role_id=role.id,
            assigned_by_user_id=actor_user_id,
            expires_at=expiry,
        )
        session.add(assignment)
        event_type = "roles.assigned"
    else:
        if (
            assignment.expires_at == expiry
            and assignment.assigned_by_user_id == actor_user_id
        ):
            return assignment

        assignment.expires_at = expiry
        assignment.assigned_by_user_id = actor_user_id
        event_type = "roles.assignment_updated"

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type="user_role",
        entity_id=user.id,
        details={
            "role_id": role.id,
            "role_name": role.name,
            "expires_at": expiry.isoformat() if expiry else None,
        },
    )
    return assignment


def remove_role(
    session: Session,
    actor_user_id: str,
    user_id: str,
    role_id: str,
) -> bool:
    """Remove a role assignment, protecting the last active Administrator."""
    _authorise(session, actor_user_id)

    user = _get_user(session, user_id)
    role = _get_role(session, role_id)
    assignment = session.get(UserRole, (user_id, role_id))

    if assignment is None:
        return False

    now = _normalise_datetime(utc_now())

    if (
        role.name == ADMIN_ROLE_NAME
        and user.is_active
        and (
            assignment.expires_at is None
            or _normalise_datetime(assignment.expires_at) > now
        )
        and _active_administrator_count(session, now) <= 1
    ):
        raise ValueError(
            "The last active Administrator assignment cannot be removed."
        )

    session.delete(assignment)
    session.flush()

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type="roles.removed",
        entity_type="user_role",
        entity_id=user.id,
        details={
            "role_id": role.id,
            "role_name": role.name,
        },
    )
    return True


def set_role_permission(
    session: Session,
    actor_user_id: str,
    role_id: str,
    permission_code: str,
    granted: bool,
) -> bool:
    """Grant or revoke a permission on a custom role."""
    _authorise(session, actor_user_id)

    role = _get_role(session, role_id)
    permission = _get_permission(session, permission_code)

    if role.is_system_role:
        raise ValueError("Permissions on system roles cannot be modified.")

    if not isinstance(granted, bool):
        raise ValueError("Permission grant status must be a boolean.")

    existing = session.get(
        RolePermission,
        (role.id, permission.id),
    )

    if granted:
        if existing is not None:
            return False

        session.add(
            RolePermission(
                role_id=role.id,
                permission_id=permission.id,
                granted_by_user_id=actor_user_id,
            )
        )
        event_type = "roles.permission_granted"
    else:
        if existing is None:
            return False

        session.delete(existing)
        session.flush()
        event_type = "roles.permission_revoked"

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type="role_permission",
        entity_id=role.id,
        details={
            "role_name": role.name,
            "permission_code": permission.code,
            "granted": granted,
        },
    )
    return True


def set_user_permission(
    session: Session,
    actor_user_id: str,
    user_id: str,
    permission_code: str,
    allowed: bool,
    reason: str,
    expires_at: datetime | None = None,
) -> UserPermission:
    """Create or update an individual permission override."""
    _authorise(session, actor_user_id)

    user = _get_user(session, user_id)
    permission = _get_permission(session, permission_code)

    if not isinstance(allowed, bool):
        raise ValueError("Permission override must be a boolean.")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A reason is required for an individual override.")

    reason = reason.strip()
    if len(reason) > 255:
        raise ValueError("Reason must not exceed 255 characters.")

    now = _normalise_datetime(utc_now())
    expiry = _validate_expiry(expires_at, now)

    override = session.get(
        UserPermission,
        (user.id, permission.id),
    )

    if override is None:
        override = UserPermission(
            user_id=user.id,
            permission_id=permission.id,
            allowed=allowed,
            reason=reason,
            granted_by_user_id=actor_user_id,
            expires_at=expiry,
        )
        session.add(override)
        event_type = "users.permission_override_created"
    else:
        if (
            override.allowed == allowed
            and override.reason == reason
            and override.expires_at == expiry
            and override.granted_by_user_id == actor_user_id
        ):
            return override

        override.allowed = allowed
        override.reason = reason
        override.granted_by_user_id = actor_user_id
        override.expires_at = expiry
        event_type = "users.permission_override_updated"

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type="user_permission",
        entity_id=user.id,
        details={
            "permission_code": permission.code,
            "allowed": allowed,
            "reason": reason,
            "expires_at": expiry.isoformat() if expiry else None,
        },
    )
    return override


def remove_user_permission(
    session: Session,
    actor_user_id: str,
    user_id: str,
    permission_code: str,
) -> bool:
    """Remove an individual override, restoring role-based evaluation."""
    _authorise(session, actor_user_id)

    user = _get_user(session, user_id)
    permission = _get_permission(session, permission_code)

    override = session.get(
        UserPermission,
        (user.id, permission.id),
    )
    if override is None:
        return False

    session.delete(override)
    session.flush()

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type="users.permission_override_removed",
        entity_type="user_permission",
        entity_id=user.id,
        details={"permission_code": permission.code},
    )
    return True


