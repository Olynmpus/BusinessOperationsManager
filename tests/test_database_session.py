import pytest

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

import src.database.session as database_session
from src.database.models import Base, User


VALID_DATABASE_STATUS = {
    "cipher_version": "test",
    "foreign_keys_enabled": True,
    "integrity": "ok",
}


def make_test_engine(path):
    return create_engine(f"sqlite:///{path}")


def test_get_session_does_not_commit_automatically(tmp_path, monkeypatch):
    engine = make_test_engine(tmp_path / "sessions.db")
    Base.metadata.create_all(engine)

    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database_session, "SessionLocal", factory)

    captured_sessions = []

    with database_session.get_session() as session:
        captured_sessions.append(session)
        session.add(
            User(
                username="test_user",
                display_name="Test User",
                password_hash="test_hash",
            )
        )
        session.flush()

    assert not captured_sessions[0].in_transaction()

    with factory() as verification_session:
        users = verification_session.scalars(select(User)).all()

    assert users == []

    engine.dispose()


def test_get_session_rolls_back_when_exception_occurs(tmp_path, monkeypatch):
    engine = make_test_engine(tmp_path / "rollback.db")
    Base.metadata.create_all(engine)

    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database_session, "SessionLocal", factory)

    with pytest.raises(ValueError, match="test failure"):
        with database_session.get_session() as session:
            session.add(
                User(
                    username="rollback_user",
                    display_name="Rollback User",
                    password_hash="test_hash",
                )
            )
            session.flush()
            raise ValueError("test failure")

    with factory() as verification_session:
        users = verification_session.scalars(select(User)).all()

    assert users == []

    engine.dispose()


def test_initialise_database_creates_new_schema(tmp_path, monkeypatch):
    database_path = tmp_path / "new_database.db"
    engine = make_test_engine(database_path)

    monkeypatch.setattr(database_session, "DATABASE_PATH", database_path)
    monkeypatch.setattr(database_session, "get_engine", lambda: engine)
    monkeypatch.setattr(
        database_session,
        "verify_database_connection",
        lambda: VALID_DATABASE_STATUS,
    )

    result = database_session.initialise_database()

    assert result == VALID_DATABASE_STATUS
    assert set(inspect(engine).get_table_names()) == set(
        Base.metadata.tables.keys()
    )

    engine.dispose()


def test_repeated_initialisation_does_not_recreate_schema(
    tmp_path, monkeypatch
):
    database_path = tmp_path / "existing_database.db"
    engine = make_test_engine(database_path)

    monkeypatch.setattr(database_session, "DATABASE_PATH", database_path)
    monkeypatch.setattr(database_session, "get_engine", lambda: engine)
    monkeypatch.setattr(
        database_session,
        "verify_database_connection",
        lambda: VALID_DATABASE_STATUS,
    )

    database_session.initialise_database()

    def unexpected_create_all(*args, **kwargs):
        raise AssertionError("Existing schema must not be recreated.")

    monkeypatch.setattr(Base.metadata, "create_all", unexpected_create_all)

    result = database_session.initialise_database()

    assert result == VALID_DATABASE_STATUS

    engine.dispose()


def test_incomplete_existing_database_is_not_modified(
    tmp_path, monkeypatch
):
    database_path = tmp_path / "incomplete_database.db"
    engine = make_test_engine(database_path)

    with engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE users (id TEXT PRIMARY KEY)")
        )

    monkeypatch.setattr(database_session, "DATABASE_PATH", database_path)
    monkeypatch.setattr(database_session, "get_engine", lambda: engine)

    with pytest.raises(RuntimeError, match="schema does not match"):
        database_session.initialise_database()

    assert set(inspect(engine).get_table_names()) == {"users"}

    engine.dispose()
