from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.database.models import (
    Base,
    Permission,
    Role,
    RolePermission,
    User,
    UserPermission,
    UserRole,
)
from src.security.permission_service import (
    PermissionDenied,
    has_permission,
    require_permission,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def create_user(db, active=True):
    user = User(
        username="testuser",
        display_name="Test User",
        password_hash="test-hash",
        is_active=active,
    )
    db.add(user)
    db.flush()
    return user


def create_permission(db, code="invoices.view"):
    permission = Permission(
        code=code,
        module=code.split(".")[0],
        action=code.split(".")[1],
        description="Test permission",
    )
    db.add(permission)
    db.flush()
    return permission


def create_role_grant(db, user, permission, expires_at=None):
    role = Role(
        name="Secretary",
        description="Test role",
    )
    db.add(role)
    db.flush()

    db.add(UserRole(
        user_id=user.id,
        role_id=role.id,
        expires_at=expires_at,
    ))
    db.add(RolePermission(
        role_id=role.id,
        permission_id=permission.id,
    ))
    db.flush()
    return role


def create_override(db, user, permission, allowed, expires_at=None):
    db.add(UserPermission(
        user_id=user.id,
        permission_id=permission.id,
        allowed=allowed,
        reason="Test override",
        expires_at=expires_at,
    ))
    db.flush()


def test_role_grant_allows_access(db):
    user = create_user(db)
    permission = create_permission(db)
    create_role_grant(db, user, permission)

    assert has_permission(db, user.id, permission.code) is True


def test_no_grant_denies_access(db):
    user = create_user(db)
    permission = create_permission(db)

    assert has_permission(db, user.id, permission.code) is False


def test_unknown_permission_is_denied(db):
    user = create_user(db)

    assert has_permission(db, user.id, "unknown.action") is False


def test_inactive_user_is_denied(db):
    user = create_user(db, active=False)
    permission = create_permission(db)
    create_override(db, user, permission, allowed=True)

    assert has_permission(db, user.id, permission.code) is False


def test_individual_allow_grants_access(db):
    user = create_user(db)
    permission = create_permission(db)
    create_override(db, user, permission, allowed=True)

    assert has_permission(db, user.id, permission.code) is True


def test_individual_deny_overrides_role_grant(db):
    user = create_user(db)
    permission = create_permission(db)
    create_role_grant(db, user, permission)
    create_override(db, user, permission, allowed=False)

    assert has_permission(db, user.id, permission.code) is False


def test_expired_override_no_longer_applies(db):
    user = create_user(db)
    permission = create_permission(db)
    create_role_grant(db, user, permission)

    expired = datetime.now(timezone.utc) - timedelta(days=1)
    create_override(db, user, permission, allowed=False, expires_at=expired)

    assert has_permission(db, user.id, permission.code) is True


def test_expired_role_does_not_grant_access(db):
    user = create_user(db)
    permission = create_permission(db)

    expired = datetime.now(timezone.utc) - timedelta(days=1)
    create_role_grant(db, user, permission, expires_at=expired)

    assert has_permission(db, user.id, permission.code) is False


def test_require_permission_raises_on_denial(db):
    user = create_user(db)
    create_permission(db)

    with pytest.raises(PermissionDenied):
        require_permission(db, user.id, "invoices.view")


def test_require_permission_returns_normally_when_allowed(db):
    user = create_user(db)
    permission = create_permission(db)
    create_override(db, user, permission, allowed=True)

    assert require_permission(db, user.id, permission.code) is None

