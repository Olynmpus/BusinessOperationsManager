from sqlalchemy import select, func
from sqlalchemy.orm import Session

from config.permissions import PERMISSIONS
from src.database.models import (
    AuditEvent,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
    utc_now,
)
from src.security.auth_service import hash_password


ADMIN_ROLE_NAME = "Administrator"
ADMIN_ROLE_DESCRIPTION = "Full administrative access to the application."


def _acquire_setup_lock(session: Session) -> None:
    """Acquire a SQLite write lock before checking first-run status."""

    if session.in_transaction():
        raise RuntimeError(
            "Administrator setup requires a fresh database session."
        )

    connection = session.connection()

    if connection.dialect.name != "sqlite":
        raise RuntimeError(
            "Administrator setup requires a SQLite database."
        )

    connection.exec_driver_sql("BEGIN IMMEDIATE")


def _validate_admin_details(
    username: str,
    display_name: str,
    password: str,
) -> tuple[str, str]:
    if not isinstance(username, str):
        raise ValueError("Username must be text.")

    if not isinstance(display_name, str):
        raise ValueError("Display name must be text.")

    if not isinstance(password, str):
        raise ValueError("Password must be text.")

    username = username.strip().casefold()
    display_name = display_name.strip()

    if not 3 <= len(username) <= 100:
        raise ValueError("Username must be between 3 and 100 characters.")

    if any(character.isspace() for character in username):
        raise ValueError("Username must not contain spaces.")

    if not display_name or len(display_name) > 150:
        raise ValueError("Display name must be between 1 and 150 characters.")

    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")

    return username, display_name


def create_initial_administrator(
    session: Session,
    username: str,
    display_name: str,
    password: str,
) -> User:
    """
    Create the first application administrator.

    Requires a fresh SQLite session.

    The service acquires a write lock before checking first-run status.
    All changes remain in the caller's transaction.
    The caller is responsible for committing or rolling back.
    """

    username, display_name = _validate_admin_details(
        username,
        display_name,
        password,
    )

    _acquire_setup_lock(session)

    existing_user_count = session.scalar(
        select(func.count()).select_from(User)
    )

    if existing_user_count:
        raise RuntimeError(
            "Initial administrator setup is unavailable because users "
            "already exist."
        )

    role = session.scalar(
        select(Role).where(Role.name == ADMIN_ROLE_NAME)
    )

    if role is None:
        role = Role(
            name=ADMIN_ROLE_NAME,
            description=ADMIN_ROLE_DESCRIPTION,
            is_system_role=True,
        )
        session.add(role)
        session.flush()

    elif not role.is_system_role:
        raise RuntimeError(
            "An existing Administrator role is not marked as a system role."
        )

    permission_records = {}

    for code, (module, action) in PERMISSIONS.items():
        permission = session.scalar(
            select(Permission).where(Permission.code == code)
        )

        if permission is None:
            permission = Permission(
                code=code,
                module=module,
                action=action,
                description=code.replace(".", " ").replace("_", " ").title(),
            )
            session.add(permission)
            session.flush()

        elif permission.module != module or permission.action != action:
            raise RuntimeError(
                f"Permission definition conflicts with configuration: {code}"
            )

        permission_records[code] = permission

    account = User(
        username=username,
        display_name=display_name,
        password_hash=hash_password(password),
        is_active=True,
        must_change_password=False,
        failed_login_attempts=0,
        password_changed_at=utc_now(),
    )

    session.add(account)
    session.flush()

    session.add(
        UserRole(
            user_id=account.id,
            role_id=role.id,
            assigned_by_user_id=account.id,
        )
    )

    for permission in permission_records.values():
        session.add(
            RolePermission(
                role_id=role.id,
                permission_id=permission.id,
                granted_by_user_id=account.id,
            )
        )

    session.add(
        AuditEvent(
            actor_user_id=account.id,
            event_type="security.initial_administrator_created",
            entity_type="user",
            entity_id=account.id,
            details={
                "username": username,
                "role": ADMIN_ROLE_NAME,
                "permissions_granted": len(permission_records),
            },
            success=True,
        )
    )

    session.flush()

    return account
