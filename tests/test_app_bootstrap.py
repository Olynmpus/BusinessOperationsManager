from contextlib import contextmanager

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.app_bootstrap import (
    complete_initial_setup,
    initialise_application,
)
from src.database.models import Base, User


@pytest.fixture
def isolated_database(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    @contextmanager
    def test_get_session():
        with Session(engine) as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

    import src.app_bootstrap as app_bootstrap

    monkeypatch.setattr(
        app_bootstrap,
        "get_session",
        test_get_session,
    )

    monkeypatch.setattr(
        app_bootstrap,
        "initialise_database",
        lambda: {
            "cipher_version": "test",
            "foreign_keys_enabled": True,
            "integrity": "ok",
        },
    )

    yield engine

    engine.dispose()


def test_startup_requires_setup_when_no_users_exist(isolated_database):
    status = initialise_application()

    assert status.setup_required is True
    assert status.database_status["integrity"] == "ok"


def test_startup_does_not_require_setup_when_user_exists(
    isolated_database,
):
    with Session(isolated_database) as session:
        session.add(
            User(
                username="existing",
                display_name="Existing User",
                password_hash="test-hash",
            )
        )
        session.commit()

    status = initialise_application()

    assert status.setup_required is False


def test_initial_setup_creates_and_commits_administrator(
    isolated_database,
):
    account_id = complete_initial_setup(
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )

    with Session(isolated_database) as session:
        account = session.scalar(
            select(User).where(User.id == account_id)
        )

    assert account is not None
    assert account.username == "admin"
    assert account.must_change_password is False


def test_second_setup_attempt_is_rejected(isolated_database):
    complete_initial_setup(
        "admin",
        "Initial Administrator",
        "A-Strong-Password-2026!",
    )

    with pytest.raises(RuntimeError, match="users already exist"):
        complete_initial_setup(
            "anotheradmin",
            "Another Administrator",
            "Another-Strong-Password-2026!",
        )


def test_invalid_setup_does_not_create_administrator(
    isolated_database,
):
    with pytest.raises(ValueError):
        complete_initial_setup(
            "admin",
            "Initial Administrator",
            "short",
        )

    with Session(isolated_database) as session:
        assert session.scalar(select(User)) is None
