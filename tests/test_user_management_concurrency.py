import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.database.models import (
    Base,
    Permission,
    Role,
    User,
    UserPermission,
    UserRole,
)
from src.security.bootstrap_service import ADMIN_ROLE_NAME
from src.security.user_management_service import set_user_active


def test_concurrent_administrator_deactivation_is_serialised(tmp_path):
    database_path = tmp_path / "user_management_concurrency.db"

    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={"timeout": 0.2},
    )
    Base.metadata.create_all(engine)

    try:
        # Create two active Administrators with users.manage permission.
        with Session(engine) as setup:
            permission = Permission(
                code="users.manage",
                module="users",
                action="manage",
                description="Manage user accounts",
            )
            role = Role(
                name=ADMIN_ROLE_NAME,
                description="Full administrative access.",
                is_system_role=True,
            )
            setup.add_all([permission, role])
            setup.flush()

            admin_one = User(
                username="adminone",
                display_name="Administrator One",
                password_hash="test-hash",
                is_active=True,
                must_change_password=False,
                failed_login_attempts=0,
            )
            admin_two = User(
                username="admintwo",
                display_name="Administrator Two",
                password_hash="test-hash",
                is_active=True,
                must_change_password=False,
                failed_login_attempts=0,
            )
            setup.add_all([admin_one, admin_two])
            setup.flush()

            for admin in (admin_one, admin_two):
                setup.add(
                    UserPermission(
                        user_id=admin.id,
                        permission_id=permission.id,
                        allowed=True,
                        reason="Concurrency test permission",
                    )
                )
                setup.add(
                    UserRole(
                        user_id=admin.id,
                        role_id=role.id,
                    )
                )

            admin_one_id = admin_one.id
            admin_two_id = admin_two.id
            setup.commit()

        # Session one deactivates the first Administrator but holds
        # the transaction open, retaining SQLite's writer lock.
        first_session = Session(engine)
        second_session = Session(engine)

        try:
            result = set_user_active(
                first_session,
                admin_one_id,
                admin_one_id,
                False,
            )

            assert result.is_active is False

            # Session two must not be able to perform its check and
            # update while session one still owns the writer lock.
            with pytest.raises(OperationalError):
                set_user_active(
                    second_session,
                    admin_two_id,
                    admin_two_id,
                    False,
                )

            second_session.rollback()

            # Once session one commits, session two can proceed.
            first_session.commit()

            # It must now see only one active Administrator and reject
            # the second deactivation.
            with pytest.raises(
                ValueError,
                match="last active Administrator",
            ):
                set_user_active(
                    second_session,
                    admin_two_id,
                    admin_two_id,
                    False,
                )

            second_session.rollback()

        finally:
            first_session.close()
            second_session.close()

        # Verify the final persisted state.
        with Session(engine) as verification:
            active_admins = verification.scalars(
                select(User).where(User.is_active.is_(True))
            ).all()

            assert len(active_admins) == 1
            assert active_admins[0].id == admin_two_id

    finally:
        engine.dispose()
