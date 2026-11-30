from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import AuditEvent, Base, User, UserSession
from src.security.auth_service import (
    ACCOUNT_LOCKOUT_DURATION,
    MAX_FAILED_LOGIN_ATTEMPTS,
    authenticate_user,
    hash_password,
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
        username="testuser",
        display_name="Test User",
        password_hash=hash_password("Correct-Password-2026!"),
        is_active=True,
        must_change_password=False,
    )
    db.add(account)
    db.flush()
    return account


def test_successful_login_creates_session(db, user):
    result = authenticate_user(
        db, "testuser", "Correct-Password-2026!"
    )

    assert result.success is True
    assert result.user_id == user.id
    assert result.session_token is not None

    stored_session = db.scalar(select(UserSession))

    assert stored_session is not None
    assert stored_session.user_id == user.id
    assert stored_session.token_hash != result.session_token
    assert len(stored_session.token_hash) == 64


def test_successful_login_resets_failed_attempts(db, user):
    user.failed_login_attempts = 3

    result = authenticate_user(
        db, "testuser", "Correct-Password-2026!"
    )

    assert result.success is True
    assert user.failed_login_attempts == 0
    assert user.locked_until is None


def test_failed_login_increments_counter(db, user):
    result = authenticate_user(
        db, "testuser", "Wrong-Password!"
    )

    assert result.success is False
    assert result.reason == "invalid_credentials"
    assert user.failed_login_attempts == 1


def test_fifth_failed_attempt_locks_account(db, user):
    for _ in range(MAX_FAILED_LOGIN_ATTEMPTS):
        result = authenticate_user(
            db, "testuser", "Wrong-Password!"
        )

    assert result.success is False
    assert result.reason == "account_locked"
    assert user.locked_until is not None


def test_locked_account_cannot_login_with_correct_password(db, user):
    now = datetime.now(timezone.utc)
    user.failed_login_attempts = MAX_FAILED_LOGIN_ATTEMPTS
    user.locked_until = now + ACCOUNT_LOCKOUT_DURATION

    result = authenticate_user(
        db,
        "testuser",
        "Correct-Password-2026!",
        now=now,
    )

    assert result.success is False
    assert result.reason == "account_locked"


def test_expired_lockout_allows_successful_login(db, user):
    now = datetime.now(timezone.utc)
    user.failed_login_attempts = MAX_FAILED_LOGIN_ATTEMPTS
    user.locked_until = now - timedelta(minutes=1)

    result = authenticate_user(
        db,
        "testuser",
        "Correct-Password-2026!",
        now=now,
    )

    assert result.success is True
    assert user.failed_login_attempts == 0
    assert user.locked_until is None


def test_inactive_account_cannot_login(db, user):
    user.is_active = False

    result = authenticate_user(
        db, "testuser", "Correct-Password-2026!"
    )

    assert result.success is False
    assert result.reason == "invalid_credentials"
    assert db.scalar(select(UserSession)) is None


def test_unknown_username_is_rejected(db):
    result = authenticate_user(
        db, "unknown", "Some-Password!"
    )

    assert result.success is False
    assert result.reason == "invalid_credentials"


def test_successful_login_records_audit_event(db, user):
    authenticate_user(
        db, "testuser", "Correct-Password-2026!"
    )

    events = db.scalars(select(AuditEvent)).all()

    assert any(
        event.event_type == "auth.login_succeeded"
        for event in events
    )


def test_lockout_records_audit_event(db, user):
    for _ in range(MAX_FAILED_LOGIN_ATTEMPTS):
        authenticate_user(
            db, "testuser", "Wrong-Password!"
        )

    events = db.scalars(select(AuditEvent)).all()

    assert any(
        event.event_type == "auth.account_locked"
        for event in events
    )


def test_authentication_does_not_commit_automatically(db, user):
    authenticate_user(
        db, "testuser", "Correct-Password-2026!"
    )

    db.rollback()

    assert db.scalar(select(UserSession)) is None
    assert db.scalar(select(AuditEvent)) is None


def test_login_requires_positive_session_lifetime(db, user):
    with pytest.raises(ValueError):
        authenticate_user(
            db,
            "testuser",
            "Correct-Password-2026!",
            session_lifetime=timedelta(seconds=0),
        )
