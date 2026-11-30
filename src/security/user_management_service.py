from datetime import datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from src.database.models import (
    Role,
    User,
    UserRole,
    UserSession,
    utc_now,
)
from src.security.audit_service import record_audit_event
from src.security.auth_service import hash_password
from src.security.bootstrap_service import ADMIN_ROLE_NAME
from src.security.permission_service import require_permission


MINIMUM_PASSWORD_LENGTH = 12
MAXIMUM_PASSWORD_LENGTH = 1024


def _normalise_datetime(value: datetime) -> datetime:
    """Make SQLite's potentially naive timestamps comparable in UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _validate_account_details(
    username: str,
    display_name: str,
) -> tuple[str, str]:
    if not isinstance(username, str):
        raise ValueError("Username must be text.")

    if not isinstance(display_name, str):
        raise ValueError("Display name must be text.")

    username = username.strip().casefold()
    display_name = display_name.strip()

    if not 3 <= len(username) <= 100:
        raise ValueError("Username must be between 3 and 100 characters.")

    if any(character.isspace() for character in username):
        raise ValueError("Username must not contain spaces.")

    if not display_name or len(display_name) > 150:
        raise ValueError(
            "Display name must be between 1 and 150 characters."
        )

    return username, display_name


def _get_user(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)

    if user is None:
        raise ValueError("User account was not found.")

    return user


def _revoke_active_sessions(
    session: Session,
    user_id: str,
    now: datetime,
) -> int:
    active_sessions = session.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    ).all()

    for user_session in active_sessions:
        user_session.revoked_at = now

    return len(active_sessions)


def _is_active_administrator(
    session: Session,
    user_id: str,
    now: datetime,
) -> bool:
    assignment = session.scalar(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.user_id == user_id,
            Role.name == ADMIN_ROLE_NAME,
            or_(
                UserRole.expires_at.is_(None),
                UserRole.expires_at > now,
            ),
        )
    )

    return assignment is not None


def _acquire_user_management_write_lock(
    session: Session,
    actor_user_id: str,
) -> None:
    """Acquire SQLite's database write lock before security-critical checks."""
    if session.get_bind().dialect.name != "sqlite":
        raise RuntimeError(
            "User-management locking currently requires SQLite."
        )

    # SQLite serialises writers. Updating the actor's active flag to itself
    # acquires the write lock without changing the account's state.
    session.execute(
        update(User)
        .where(User.id == actor_user_id)
        .values(is_active=User.is_active)
    )

def _active_administrator_count(
    session: Session,
    now: datetime,
) -> int:
    administrator_ids = session.scalars(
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

    return len(administrator_ids)


def create_user(
    session: Session,
    actor_user_id: str,
    username: str,
    display_name: str,
    temporary_password: str,
) -> User:
    """
    Create a user account requiring a password change at first login.

    The new account receives no roles or permissions automatically.
    The caller is responsible for committing or rolling back.
    """
    require_permission(session, actor_user_id, "users.manage")

    username, display_name = _validate_account_details(
        username,
        display_name,
    )

    if not isinstance(temporary_password, str):
        raise ValueError("Temporary password must be text.")

    if not MINIMUM_PASSWORD_LENGTH <= len(temporary_password) <= MAXIMUM_PASSWORD_LENGTH:
        raise ValueError(
            "Temporary password must contain between "
            f"{MINIMUM_PASSWORD_LENGTH} and {MAXIMUM_PASSWORD_LENGTH} characters."
        )

    existing_user = session.scalar(
        select(User).where(User.username == username)
    )

    if existing_user is not None:
        raise ValueError("That username is already in use.")

    user = User(
        username=username,
        display_name=display_name,
        password_hash=hash_password(temporary_password),
        is_active=True,
        must_change_password=True,
        failed_login_attempts=0,
        locked_until=None,
        password_changed_at=None,
    )

    session.add(user)
    session.flush()

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type="users.created",
        entity_type="user",
        entity_id=user.id,
        details={
            "username": username,
            "must_change_password": True,
        },
    )

    return user


def update_user_details(
    session: Session,
    actor_user_id: str,
    target_user_id: str,
    username: str | None = None,
    display_name: str | None = None,
) -> User:
    """Update a user's username and/or display name."""
    require_permission(session, actor_user_id, "users.manage")
    user = _get_user(session, target_user_id)

    if username is None and display_name is None:
        raise ValueError("At least one account detail must be provided.")

    changes = {}

    if username is not None:
        if not isinstance(username, str):
            raise ValueError("Username must be text.")

        new_username = username.strip().casefold()

        if not 3 <= len(new_username) <= 100:
            raise ValueError(
                "Username must be between 3 and 100 characters."
            )

        if any(character.isspace() for character in new_username):
            raise ValueError("Username must not contain spaces.")

        duplicate = session.scalar(
            select(User).where(
                User.username == new_username,
                User.id != target_user_id,
            )
        )

        if duplicate is not None:
            raise ValueError("That username is already in use.")

        if user.username != new_username:
            changes["username"] = {
                "old": user.username,
                "new": new_username,
            }
            user.username = new_username

    if display_name is not None:
        if not isinstance(display_name, str):
            raise ValueError("Display name must be text.")

        new_display_name = display_name.strip()

        if not new_display_name or len(new_display_name) > 150:
            raise ValueError(
                "Display name must be between 1 and 150 characters."
            )

        if user.display_name != new_display_name:
            changes["display_name"] = {
                "old": user.display_name,
                "new": new_display_name,
            }
            user.display_name = new_display_name

    if changes:
        record_audit_event(
            session=session,
            actor_user_id=actor_user_id,
            event_type="users.details_updated",
            entity_type="user",
            entity_id=user.id,
            details=changes,
        )

    return user


def set_user_active(
    session: Session,
    actor_user_id: str,
    target_user_id: str,
    is_active: bool,
    now: datetime | None = None,
) -> User:
    """
    Activate or deactivate an account.

    Deactivation is rejected if it would leave no active Administrator.
    All unrevoked sessions are revoked when an account is deactivated.
    """
# Acquire the SQLite write lock before permission and account-state checks.
    _acquire_user_management_write_lock(session, actor_user_id)
    require_permission(session, actor_user_id, "users.manage")

    if not isinstance(is_active, bool):
        raise ValueError("Account active status must be a boolean.")

    user = _get_user(session, target_user_id)
    current_time = _normalise_datetime(now or utc_now())

    if user.is_active == is_active:
        return user

    if not is_active and _is_active_administrator(
        session,
        user.id,
        current_time,
    ):
        if _active_administrator_count(session, current_time) <= 1:
            raise ValueError(
                "The last active Administrator account cannot be deactivated."
            )

    user.is_active = is_active
    revoked_count = 0

    if not is_active:
        revoked_count = _revoke_active_sessions(
            session,
            user.id,
            current_time,
        )

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type=(
            "users.activated" if is_active else "users.deactivated"
        ),
        entity_type="user",
        entity_id=user.id,
        details={
            "username": user.username,
            "is_active": is_active,
            "sessions_revoked": revoked_count,
        },
    )

    return user


def force_user_password_change(
    session: Session,
    actor_user_id: str,
    target_user_id: str,
    now: datetime | None = None,
) -> User:
    """Require a user to change their password at their next login."""
    require_permission(session, actor_user_id, "users.manage")


    user = _get_user(session, target_user_id)
    current_time = _normalise_datetime(now or utc_now())

    user.must_change_password = True

    revoked_count = _revoke_active_sessions(
        session,
        user.id,
        current_time,
    )

    record_audit_event(
        session=session,
        actor_user_id=actor_user_id,
        event_type="users.password_change_required",
        entity_type="user",
        entity_id=user.id,
        details={
            "username": user.username,
            "sessions_revoked": revoked_count,
        },
    )

    return user








