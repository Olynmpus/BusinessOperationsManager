from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import AuditEvent, Base, User, UserSession
from src.security.auth_service import (
    authenticate_user,
    change_user_password,
    hash_password,
    verify_password,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


@pytest.fixture
def user(db):
    account = User(
        username="passworduser",
        display_name="Password User",
        password_hash=hash_password("Original-Password-2026!"),
        is_active=True,
        must_change_password=False,
    )
    db.add(account)
    db.flush()
    return account


def create_session(db, username, password):
    result = authenticate_user(db, username, password)
    assert result.success is True
    return result.session_token


def test_password_change_updates_password_hash(db, user):
    result = change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    assert result is True
    assert verify_password(
        "New-Password-2026!Secure",
        user.password_hash,
    )
    assert not verify_password(
        "Original-Password-2026!",
        user.password_hash,
    )


def test_password_change_clears_forced_change_flag(db, user):
    user.must_change_password = True

    result = change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    assert result is True
    assert user.must_change_password is False


def test_password_change_updates_password_changed_at(db, user):
    now = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)

    change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
        now=now,
    )

    assert user.password_changed_at.replace(tzinfo=timezone.utc) == now


def test_password_change_revokes_all_active_sessions(db, user):
    first_token = create_session(
        db, "passworduser", "Original-Password-2026!"
    )
    second_token = create_session(
        db, "passworduser", "Original-Password-2026!"
    )

    result = change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    assert result is True

    sessions = db.scalars(
        select(UserSession).where(UserSession.user_id == user.id)
    ).all()

    assert len(sessions) == 2
    assert all(item.revoked_at is not None for item in sessions)


def test_password_change_rejects_incorrect_current_password(db, user):
    result = change_user_password(
        db,
        user.id,
        "Wrong-Current-Password!",
        "New-Password-2026!Secure",
    )

    assert result is False
    assert verify_password(
        "Original-Password-2026!",
        user.password_hash,
    )

    events = db.scalars(select(AuditEvent)).all()
    assert any(
        event.event_type == "auth.password_change_failed"
        for event in events
    )


def test_password_change_rejects_inactive_user(db, user):
    user.is_active = False

    result = change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    assert result is False


def test_password_change_rejects_short_password(db, user):
    with pytest.raises(ValueError):
        change_user_password(
            db,
            user.id,
            "Original-Password-2026!",
            "Short1!",
        )


def test_password_change_rejects_same_password(db, user):
    with pytest.raises(ValueError):
        change_user_password(
            db,
            user.id,
            "Original-Password-2026!",
            "Original-Password-2026!",
        )


def test_password_change_records_successful_audit_event(db, user):
    user.must_change_password = True

    change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "auth.password_changed"
        )
    )

    assert event is not None
    assert event.success is True
    assert event.details["forced_change"] is True


def test_password_change_does_not_commit_automatically(db, user):
    user_id = user.id

    # Persist the test account before testing the password change.
    db.commit()

    result = change_user_password(
        db,
        user_id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    assert result is True

    # Roll back the password change.
    db.rollback()

    # Reload the account from the database.
    reloaded_user = db.get(User, user_id)

    assert reloaded_user is not None
    assert verify_password(
        "Original-Password-2026!",
        reloaded_user.password_hash,
    )
    assert reloaded_user.must_change_password is False


def test_password_change_revokes_sessions_and_audits_without_password_data(
    db, user
):
    create_session(db, "passworduser", "Original-Password-2026!")

    change_user_password(
        db,
        user.id,
        "Original-Password-2026!",
        "New-Password-2026!Secure",
    )

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "auth.password_changed"
        )
    )

    assert event.details["sessions_revoked"] == 1
    assert "password" not in str(event.details).lower()
    assert "Original-Password-2026!" not in str(event.details)
    assert "New-Password-2026!Secure" not in str(event.details)

