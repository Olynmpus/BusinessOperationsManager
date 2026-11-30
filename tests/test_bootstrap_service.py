import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from config.permissions import PERMISSIONS
from src.database.models import (
    AuditEvent,
    Base,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)
from src.security.bootstrap_service import (
    ADMIN_ROLE_NAME,
    create_initial_administrator,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def test_creates_initial_administrator_with_all_permissions(db):
    account = create_initial_administrator(
        db,
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )

    assert account.username == "admin"
    assert account.is_active is True
    assert account.must_change_password is False
    assert account.password_hash != "A-Strong-Password-2026!"

    role = db.scalar(
        select(Role).where(Role.name == ADMIN_ROLE_NAME)
    )

    assert role is not None
    assert role.is_system_role is True

    assignment = db.scalar(
        select(UserRole).where(UserRole.user_id == account.id)
    )

    assert assignment is not None
    assert assignment.role_id == role.id

    grants = db.scalars(
        select(RolePermission).where(RolePermission.role_id == role.id)
    ).all()

    assert len(grants) == len(PERMISSIONS)

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type
            == "security.initial_administrator_created"
        )
    )

    assert event is not None
    assert event.actor_user_id == account.id


def test_all_configured_permissions_are_created(db):
    create_initial_administrator(
        db,
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )

    stored_codes = set(
        db.scalars(select(Permission.code)).all()
    )

    assert stored_codes == set(PERMISSIONS.keys())


def test_second_initial_administrator_is_rejected(db):
    create_initial_administrator(
        db,
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )
    db.commit()

    with pytest.raises(RuntimeError, match="users already exist"):
        create_initial_administrator(
            db,
            "anotheradmin",
            "Another Administrator",
            "Another-Strong-Password-2026!",
        )

    assert db.query(User).count() == 1


@pytest.mark.parametrize(
    ("username", "display_name", "password"),
    [
        ("", "Administrator", "A-Strong-Password-2026!"),
        ("ab", "Administrator", "A-Strong-Password-2026!"),
        ("admin user", "Administrator", "A-Strong-Password-2026!"),
        ("admin", "", "A-Strong-Password-2026!"),
        ("admin", "Administrator", "short"),
        ("admin", "Administrator", ""),
    ],
)
def test_invalid_administrator_details_are_rejected(
    db,
    username,
    display_name,
    password,
):
    with pytest.raises(ValueError):
        create_initial_administrator(
            db,
            username,
            display_name,
            password,
        )

    assert db.query(User).count() == 0


def test_setup_does_not_commit_automatically(db):
    create_initial_administrator(
        db,
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )

    db.rollback()

    assert db.query(User).count() == 0
    assert db.query(Role).count() == 0
    assert db.query(Permission).count() == 0
    assert db.query(AuditEvent).count() == 0


def test_existing_conflicting_permission_is_rejected(db):
    db.add(
        Permission(
            code="dashboard.view",
            module="incorrect",
            action="view",
            description="Conflicting definition",
        )
    )
    db.commit()

    with pytest.raises(RuntimeError, match="conflicts"):
        create_initial_administrator(
            db,
            "admin",
            "Initial Administrator",
            "A-Strong-Password-2026!",
        )

    db.rollback()
    assert db.query(User).count() == 0


def test_existing_non_system_administrator_role_is_rejected(db):
    db.add(
        Role(
            name=ADMIN_ROLE_NAME,
            description="Unexpected role",
            is_system_role=False,
        )
    )
    db.commit()

    with pytest.raises(RuntimeError, match="not marked as a system role"):
        create_initial_administrator(
            db,
            "admin",
            "Initial Administrator",
            "A-Strong-Password-2026!",
        )

    db.rollback()
    assert db.query(User).count() == 0

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


def test_concurrent_initial_setup_creates_only_one_administrator(tmp_path):
    database_path = tmp_path / "bootstrap-concurrency.db"

    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={
            "timeout": 10,
            "check_same_thread": False,
        },
    )

    Base.metadata.create_all(engine)
    start_together = Barrier(2)

    def attempt_setup(username):
        with Session(engine) as session:
            start_together.wait(timeout=10)

            try:
                account = create_initial_administrator(
                    session,
                    username,
                    f"Administrator {username}",
                    "A-Strong-Password-2026!",
                )

                session.commit()
                return ("created", account.id)

            except RuntimeError:
                session.rollback()
                return ("rejected", None)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(attempt_setup, "admin_one")
            second = executor.submit(attempt_setup, "admin_two")

            results = [
                first.result(timeout=30),
                second.result(timeout=30),
            ]

        assert sorted(result[0] for result in results) == [
            "created",
            "rejected",
        ]

        with Session(engine) as session:
            users = session.scalars(select(User)).all()

            assert len(users) == 1
            assert users[0].username in {"admin_one", "admin_two"}

    finally:
        engine.dispose()
