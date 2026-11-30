from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import AuditEvent, Base, User, UserSession
from src.security.auth_service import (
    authenticate_user,
    get_authenticated_user,
    logout_user,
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
def authenticated(db):
    user = User(
        username="sessionuser",
        display_name="Session User",
        password_hash=hash_password("Correct-Password-2026!"),
        is_active=True,
        must_change_password=False,
    )
    db.add(user)
    db.flush()

    result = authenticate_user(
        db, "sessionuser", "Correct-Password-2026!"
    )

    return user, result.session_token


def test_valid_session_returns_user(db, authenticated):
    user, token = authenticated

    result = get_authenticated_user(db, token)

    assert result is not None
    assert result.id == user.id


def test_invalid_token_is_rejected(db):
    assert get_authenticated_user(db, "invalid-token") is None


def test_empty_token_is_rejected(db):
    assert get_authenticated_user(db, "") is None


def test_expired_session_is_rejected(db, authenticated):
    user, token = authenticated

    user_session = db.scalar(select(UserSession))
    user_session.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    )

    result = get_authenticated_user(db, token)

    assert result is None


def test_revoked_session_is_rejected(db, authenticated):
    user, token = authenticated

    user_session = db.scalar(select(UserSession))
    user_session.revoked_at = datetime.now(timezone.utc)

    result = get_authenticated_user(db, token)

    assert result is None


def test_inactive_user_session_is_rejected_and_revoked(db, authenticated):
    user, token = authenticated
    user.is_active = False

    result = get_authenticated_user(db, token)

    assert result is None

    user_session = db.scalar(select(UserSession))
    assert user_session.revoked_at is not None


def test_valid_session_updates_last_seen(db, authenticated):
    user, token = authenticated
    now = datetime.now(timezone.utc)

    get_authenticated_user(db, token, now=now)

    user_session = db.scalar(select(UserSession))

    assert user_session.last_seen_at.replace(tzinfo=timezone.utc) == now


def test_logout_revokes_session(db, authenticated):
    user, token = authenticated

    result = logout_user(db, token)

    assert result is True

    user_session = db.scalar(select(UserSession))
    assert user_session.revoked_at is not None


def test_logged_out_session_cannot_be_reused(db, authenticated):
    user, token = authenticated

    logout_user(db, token)

    assert get_authenticated_user(db, token) is None


def test_logout_records_audit_event(db, authenticated):
    user, token = authenticated

    logout_user(db, token)

    events = db.scalars(select(AuditEvent)).all()

    assert any(
        event.event_type == "auth.logout"
        for event in events
    )


def test_logout_unknown_token_returns_false(db):
    assert logout_user(db, "unknown-token") is False


def test_logout_does_not_commit_automatically(db, authenticated):
    user, token = authenticated

    # Persist the original session before testing logout rollback.
    db.commit()

    logout_user(db, token)
    db.rollback()

    user_session = db.scalar(select(UserSession))

    assert user_session is not None
    assert user_session.revoked_at is None

