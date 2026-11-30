from datetime import datetime, timedelta, timezone

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import (
    AuditEvent,
    Base,
    Permission,
    Role,
    RolePermission,
    User,
    UserPermission,
    UserRole,
)
from src.security.bootstrap_service import ADMIN_ROLE_NAME
from src.security.permission_service import PermissionDenied, has_permission
from src.security.role_management_service import (
    assign_role,
    create_role,
    remove_role,
    remove_user_permission,
    set_role_permission,
    set_user_permission,
    update_role,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_user(db, username="testuser"):
    user = User(
        username=username,
        display_name=username.title(),
        password_hash="test-password-hash",
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    db.flush()
    return user


def make_actor(db):
    actor = make_user(db, "securityadmin")

    permission = Permission(
        code="security.manage",
        module="security",
        action="manage",
        description="Manage security settings",
    )
    db.add(permission)
    db.flush()

    db.add(
        UserPermission(
            user_id=actor.id,
            permission_id=permission.id,
            allowed=True,
            reason="Authorised security test actor",
        )
    )
    db.flush()
    return actor


def make_permission(db, code="invoices.view"):
    permission = Permission(
        code=code,
        module=code.split(".")[0],
        action=code.split(".")[1],
        description="Test permission",
    )
    db.add(permission)
    db.flush()
    return permission


def make_admin_role(db):
    role = Role(
        name=ADMIN_ROLE_NAME,
        description="Full administrative access.",
        is_system_role=True,
    )
    db.add(role)
    db.flush()
    return role


def make_admin_assignment(db, user, role):
    assignment = UserRole(
        user_id=user.id,
        role_id=role.id,
    )
    db.add(assignment)
    db.flush()
    return assignment


def test_create_role_creates_custom_role_and_audit_event(db):
    actor = make_actor(db)

    role = create_role(
        db,
        actor.id,
        "Finance Officer",
        "Can manage finance operations.",
    )

    assert role.name == "Finance Officer"
    assert role.description == "Can manage finance operations."
    assert role.is_system_role is False

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "roles.created",
            AuditEvent.entity_id == role.id,
        )
    )
    assert event is not None
    assert event.actor_user_id == actor.id


def test_create_role_rejects_duplicate_name_case_insensitively(db):
    actor = make_actor(db)

    create_role(db, actor.id, "Finance Officer", "Finance access.")

    with pytest.raises(ValueError, match="already exists"):
        create_role(db, actor.id, "FINANCE OFFICER", "Another description.")


def test_create_role_rejects_reserved_administrator_name(db):
    actor = make_actor(db)

    with pytest.raises(ValueError, match="reserved"):
        create_role(
            db,
            actor.id,
            "Administrator",
            "Attempt to create administrator role.",
        )


def test_create_role_requires_security_permission(db):
    actor = make_user(db, "unauthorised")

    with pytest.raises(PermissionDenied):
        create_role(db, actor.id, "Finance Officer", "Finance access.")


def test_update_role_updates_custom_role_and_audits(db):
    actor = make_actor(db)
    role = create_role(db, actor.id, "Finance Officer", "Old description.")

    updated = update_role(
        db,
        actor.id,
        role.id,
        name="Senior Finance Officer",
        description="Updated finance responsibilities.",
    )

    assert updated.name == "Senior Finance Officer"
    assert updated.description == "Updated finance responsibilities."

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "roles.updated",
            AuditEvent.entity_id == role.id,
        )
    )
    assert event is not None


def test_update_role_rejects_system_role(db):
    actor = make_actor(db)
    role = make_admin_role(db)

    with pytest.raises(ValueError, match="System roles"):
        update_role(db, actor.id, role.id, description="Changed description.")


def test_assign_role_assigns_custom_role_and_audits(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")

    assignment = assign_role(db, actor.id, target.id, role.id)

    assert assignment.user_id == target.id
    assert assignment.role_id == role.id
    assert assignment.assigned_by_user_id == actor.id
    assert assignment.expires_at is None

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "roles.assigned",
            AuditEvent.entity_id == target.id,
        )
    )
    assert event is not None


def test_assign_role_supports_future_expiry(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Temporary Finance", "Temporary access.")
    expiry = datetime.now(timezone.utc) + timedelta(days=30)

    assignment = assign_role(
        db,
        actor.id,
        target.id,
        role.id,
        expires_at=expiry,
    )

    assert assignment.expires_at is not None
    assert assignment.expires_at.replace(tzinfo=timezone.utc) == expiry


def test_assign_role_rejects_expiry_in_the_past(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")
    expiry = datetime.now(timezone.utc) - timedelta(days=1)

    with pytest.raises(ValueError, match="future"):
        assign_role(db, actor.id, target.id, role.id, expires_at=expiry)


def test_assign_role_rejects_expiring_administrator_assignment(db):
    actor = make_actor(db)
    role = make_admin_role(db)
    target = make_user(db, "target")
    expiry = datetime.now(timezone.utc) + timedelta(days=30)

    with pytest.raises(ValueError, match="cannot have an expiry"):
        assign_role(db, actor.id, target.id, role.id, expires_at=expiry)


def test_remove_role_removes_assignment_and_audits(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")
    assign_role(db, actor.id, target.id, role.id)

    removed = remove_role(db, actor.id, target.id, role.id)

    assert removed is True
    assert db.get(UserRole, (target.id, role.id)) is None
    assert db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "roles.removed",
            AuditEvent.entity_id == target.id,
        )
    ) is not None


def test_remove_role_returns_false_when_assignment_does_not_exist(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")

    assert remove_role(db, actor.id, target.id, role.id) is False


def test_remove_role_protects_last_active_administrator(db):
    actor = make_actor(db)
    role = make_admin_role(db)
    make_admin_assignment(db, actor, role)

    with pytest.raises(ValueError, match="last active Administrator"):
        remove_role(db, actor.id, actor.id, role.id)

    assert db.get(UserRole, (actor.id, role.id)) is not None


def test_set_role_permission_grants_and_revokes_permission(db):
    actor = make_actor(db)
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")
    target = make_user(db, "target")
    permission = make_permission(db)

    assert set_role_permission(
        db, actor.id, role.id, permission.code, True
    ) is True

    assign_role(db, actor.id, target.id, role.id)

    assert has_permission(db, target.id, permission.code) is True

    assert set_role_permission(
        db, actor.id, role.id, permission.code, False
    ) is True

    assert has_permission(db, target.id, permission.code) is False


def test_set_role_permission_is_idempotent(db):
    actor = make_actor(db)
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")
    permission = make_permission(db)

    assert set_role_permission(
        db, actor.id, role.id, permission.code, True
    ) is True

    assert set_role_permission(
        db, actor.id, role.id, permission.code, True
    ) is False

    assert len(
        db.scalars(
            select(RolePermission).where(
                RolePermission.role_id == role.id,
                RolePermission.permission_id == permission.id,
            )
        ).all()
    ) == 1


def test_set_role_permission_rejects_system_role(db):
    actor = make_actor(db)
    role = make_admin_role(db)
    permission = make_permission(db)

    with pytest.raises(ValueError, match="system roles"):
        set_role_permission(
            db, actor.id, role.id, permission.code, False
        )


def test_set_role_permission_rejects_unknown_permission(db):
    actor = make_actor(db)
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")

    with pytest.raises(ValueError, match="does not exist"):
        set_role_permission(
            db, actor.id, role.id, "unknown.permission", True
        )


def test_set_user_permission_creates_individual_override(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    permission = make_permission(db)

    override = set_user_permission(
        db,
        actor.id,
        target.id,
        permission.code,
        True,
        "Temporary access for testing.",
    )

    assert override.allowed is True
    assert override.reason == "Temporary access for testing."
    assert override.granted_by_user_id == actor.id
    assert has_permission(db, target.id, permission.code) is True

    assert db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "users.permission_override_created",
            AuditEvent.entity_id == target.id,
        )
    ) is not None


def test_set_user_permission_updates_existing_override(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    permission = make_permission(db)

    first = set_user_permission(
        db,
        actor.id,
        target.id,
        permission.code,
        True,
        "Initial approval.",
    )

    second = set_user_permission(
        db,
        actor.id,
        target.id,
        permission.code,
        False,
        "Access withdrawn.",
    )

    assert first.id if hasattr(first, "id") else first.user_id == target.id
    assert second.allowed is False
    assert second.reason == "Access withdrawn."

    overrides = db.scalars(
        select(UserPermission).where(
            UserPermission.user_id == target.id,
            UserPermission.permission_id == permission.id,
        )
    ).all()
    assert len(overrides) == 1


def test_set_user_permission_requires_a_reason(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    permission = make_permission(db)

    with pytest.raises(ValueError, match="reason is required"):
        set_user_permission(
            db,
            actor.id,
            target.id,
            permission.code,
            True,
            "   ",
        )


def test_remove_user_permission_restores_role_based_access(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    role = create_role(db, actor.id, "Finance Officer", "Finance access.")
    permission = make_permission(db)

    set_role_permission(db, actor.id, role.id, permission.code, True)
    assign_role(db, actor.id, target.id, role.id)

    set_user_permission(
        db,
        actor.id,
        target.id,
        permission.code,
        False,
        "Temporary restriction.",
    )
    assert has_permission(db, target.id, permission.code) is False

    assert remove_user_permission(
        db, actor.id, target.id, permission.code
    ) is True

    assert has_permission(db, target.id, permission.code) is True


def test_remove_user_permission_returns_false_when_no_override_exists(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    permission = make_permission(db)

    assert remove_user_permission(
        db, actor.id, target.id, permission.code
    ) is False


def test_individual_override_supports_expiry(db):
    actor = make_actor(db)
    target = make_user(db, "target")
    permission = make_permission(db)
    expiry = datetime.now(timezone.utc) + timedelta(days=7)

    override = set_user_permission(
        db,
        actor.id,
        target.id,
        permission.code,
        True,
        "Temporary access.",
        expires_at=expiry,
    )

    assert override.expires_at is not None
    assert override.expires_at.replace(tzinfo=timezone.utc) == expiry
