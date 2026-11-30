from dataclasses import dataclass

from sqlalchemy import func, select

from src.database.models import User
from src.database.session import get_session, initialise_database
from src.security.bootstrap_service import create_initial_administrator


@dataclass(frozen=True)
class ApplicationStatus:
    database_status: dict
    setup_required: bool


def initialise_application() -> ApplicationStatus:
    """
    Initialise and verify the database, then determine whether
    first-run administrator setup is required.
    """

    database_status = initialise_database()

    with get_session() as session:
        user_count = session.scalar(
            select(func.count()).select_from(User)
        )

    return ApplicationStatus(
        database_status=database_status,
        setup_required=(user_count == 0),
    )


def complete_initial_setup(
    username: str,
    display_name: str,
    password: str,
) -> str:
    """
    Create and commit the first administrator.

    The bootstrap service acquires the SQLite write lock and
    rechecks that no users exist before creating the account.
    """

    with get_session() as session:
        try:
            account = create_initial_administrator(
                session=session,
                username=username,
                display_name=display_name,
                password=password,
            )

            account_id = account.id
            session.commit()

            return account_id

        except Exception:
            session.rollback()
            raise
