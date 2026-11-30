from datetime import datetime, timedelta, timezone

import pytest

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.database.models import (
    AuditEvent,
    Base,
    Permission,
    UserPermission,
    Role,
    User,
    UserRole,
    UserSession,
)
from src.security.auth_service import verify_password
from src.security.bootstrap_service import ADMIN_ROLE_NAME
from src.security.user_management_service import (
    create_user,
    force_user_password_change,
    set_user_active,
    update_user_details,
)


@pytest.fixture
def db():
    from sqlalchemy import create_engine

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_user(db, username="admin", display_name="Administrator"):
    user = User(
        username=username,
        display_name=display_name,
        password_hash="existing-password-hash",
        is_active=True,
        must_change_password=False,
        failed_login_attempts=0,
    )
    db.add(user)
    db.flush()

    permission = db.scalar(
        select(Permission).where(Permission.code == "users.manage")
    )
    if permission is None:
        permission = Permission(
            code="users.manage",
            module="users",
            action="manage",
            description="Manage user accounts",
        )
        db.add(permission)
        db.flush()

    db.add(
        UserPermission(
            user_id=user.id,
            permission_id=permission.id,
            allowed=True,
            reason="Authorised test actor",
        )
    )
    db.flush()
    return user


def make_administrator(db, user):
    role = db.scalar(
        select(Role).where(Role.name == ADMIN_ROLE_NAME)
    )

    if role is None:
        role = Role(
            name=ADMIN_ROLE_NAME,
            description="Full administrative access.",
            is_system_role=True,
        )
        db.add(role)
        db.flush()

    db.add(
        UserRole(
            user_id=user.id,
            role_id=role.id,
        )
    )
    db.flush()
    return role


def make_session(db, user, token_hash="test-token"):
    user_session = UserSession(
        user_id=user.id,
        token_hash=token_hash,
        created_at=datetime.now(timezone.utc),
        last_seen_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=12),
    )
    db.add(user_session)
    db.flush()
    return user_session


def test_create_user_requires_password_change_and_records_audit(db):
    actor = make_user(db)

    user = create_user(
        db,
        actor.id,
        "  NewUser  ",
        "New User",
        "Temporary-Password-2026!",
    )

    assert user.username == "newuser"
    assert user.display_name == "New User"
    assert user.is_active is True
    assert user.must_change_password is True
    assert user.password_changed_at is None
    assert verify_password(
        "Temporary-Password-2026!",
        user.password_hash,
    )

    assert db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.created",
            AuditEvent.entity_id == user.id,
        )
    ) is not None


def test_create_user_does_not_assign_roles(db):
    actor = make_user(db)

    user = create_user(
        db,
        actor.id,
        "newuser",
        "New User",
        "Temporary-Password-2026!",
    )

    assert db.scalar(
        select(UserRole).where(UserRole.user_id == user.id)
    ) is None


def test_create_user_rejects_duplicate_username(db):
    actor = make_user(db)
    make_user(db, "existing", "Existing User")

    with pytest.raises(ValueError, match="already in use"):
        create_user(
            db,
            actor.id,
            "EXISTING",
            "Another User",
            "Temporary-Password-2026!",
        )


@pytest.mark.parametrize(
    "username, display_name, password",
    [
        ("ab", "Valid Name", "Temporary-Password-2026!"),
        ("invalid name", "Valid Name", "Temporary-Password-2026!"),
        ("validname", "", "Temporary-Password-2026!"),
        ("validname", "Valid Name", "short"),
    ],
)
def test_create_user_rejects_invalid_details(
    db,
    username,
    display_name,
    password,
):
    actor = make_user(db)

    with pytest.raises(ValueError):
        create_user(
            db,
            actor.id,
            username,
            display_name,
            password,
        )


def test_update_user_details_changes_username_and_display_name(db):
    actor = make_user(db)
    target = make_user(db, "olduser", "Old Name")

    updated = update_user_details(
        db,
        actor.id,
        target.id,
        username=" NewUser ",
        display_name="New Name",
    )

    assert updated.username == "newuser"
    assert updated.display_name == "New Name"

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.details_updated",
            AuditEvent.entity_id == target.id,
        )
    )
    assert event is not None
    assert "username" in event.details
    assert "display_name" in event.details


def test_update_user_rejects_duplicate_username(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")
    make_user(db, "existing", "Existing")

    with pytest.raises(ValueError, match="already in use"):
        update_user_details(
            db,
            actor.id,
            target.id,
            username="existing",
        )


def test_update_user_requires_at_least_one_detail(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")

    with pytest.raises(ValueError, match="At least one"):
        update_user_details(db, actor.id, target.id)


def test_cannot_deactivate_last_active_administrator(db):
    admin = make_user(db)
    make_administrator(db, admin)

    with pytest.raises(ValueError, match="last active Administrator"):
        set_user_active(db, admin.id, admin.id, False)

    assert admin.is_active is True


def test_can_deactivate_administrator_if_another_is_active(db):
    first_admin = make_user(db, "admin1", "Administrator One")
    second_admin = make_user(db, "admin2", "Administrator Two")

    make_administrator(db, first_admin)
    make_administrator(db, second_admin)

    set_user_active(db, first_admin.id, first_admin.id, False)

    assert first_admin.is_active is False
    assert second_admin.is_active is True


def test_deactivation_revokes_sessions_and_records_audit(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")
    user_session = make_session(db, target)

    set_user_active(db, actor.id, target.id, False)

    assert target.is_active is False
    assert user_session.revoked_at is not None

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.deactivated",
            AuditEvent.entity_id == target.id,
        )
    )
    assert event is not None
    assert event.details["sessions_revoked"] == 1


def test_reactivation_records_audit(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")
    target.is_active = False
    db.flush()

    set_user_active(db, actor.id, target.id, True)

    assert target.is_active is True
    assert db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.activated",
            AuditEvent.entity_id == target.id,
        )
    ) is not None


def test_deactivation_of_non_administrator_is_allowed(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")

    set_user_active(db, actor.id, target.id, False)

    assert target.is_active is False


def test_force_password_change_revokes_sessions(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")
    user_session = make_session(db, target)

    force_user_password_change(db, actor.id, target.id)

    assert target.must_change_password is True
    assert user_session.revoked_at is not None

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.password_change_required",
            AuditEvent.entity_id == target.id,
        )
    )
    assert event is not None
    assert event.details["sessions_revoked"] == 1


def test_user_not_found_is_rejected(db):
    actor = make_user(db)

    with pytest.raises(ValueError, match="not found"):
        set_user_active(db, actor.id, "missing-user", False)


def test_repeating_same_active_status_does_not_create_audit_event(db):
    actor = make_user(db)
    target = make_user(db, "target", "Target")

    set_user_active(db, actor.id, target.id, True)

    events = db.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == target.id
        )
    ).all()

    assert events == []



def test_user_without_management_permission_cannot_create_user(db):
    unauthorised_actor = User(
        username="unauthorised",
        display_name="Unauthorised User",
        password_hash="test-hash",
        is_active=True,
    )
    db.add(unauthorised_actor)
    db.flush()

    with pytest.raises(Exception) as error:
        create_user(
            db,
            unauthorised_actor.id,
            "blockeduser",
            "Blocked User",
            "Temporary-Password-2026!",
        )

    from src.security.permission_service import PermissionDenied
    assert isinstance(error.value, PermissionDenied)

    assert db.scalar(
        select(User).where(User.username == "blockeduser")
    ) is None


