import hashlib
import secrets

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.database.models import User, UserSession, utc_now
from src.security.audit_service import record_audit_event


_password_hasher = PasswordHasher()

MAX_FAILED_LOGIN_ATTEMPTS = 5
ACCOUNT_LOCKOUT_DURATION = timedelta(minutes=15)
DEFAULT_SESSION_LIFETIME = timedelta(hours=12)


@dataclass
class LoginResult:
    success: bool
    user_id: str | None = None
    session_token: str | None = None
    must_change_password: bool = False
    reason: str | None = None


def _normalise_datetime(value: datetime) -> datetime:
    """Ensure datetimes are timezone-aware and expressed in UTC."""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""

    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")

    return _password_hasher.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify a password against its stored Argon2 hash."""

    if not isinstance(password, str) or not isinstance(encoded_hash, str):
        return False

    if not password or not encoded_hash:
        return False

    try:
        return _password_hasher.verify(encoded_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def password_needs_rehash(encoded_hash: str) -> bool:
    """Check whether a stored password hash needs updating."""

    if not isinstance(encoded_hash, str) or not encoded_hash:
        return False

    try:
        return _password_hasher.check_needs_rehash(encoded_hash)
    except (VerificationError, InvalidHashError, ValueError):
        return False


def authenticate_user(
    session: Session,
    username: str,
    password: str,
    now: datetime | None = None,
    session_lifetime: timedelta = DEFAULT_SESSION_LIFETIME,
) -> LoginResult:
    """Authenticate a user, apply lockout policy and create a session."""

    current_time = _normalise_datetime(now or utc_now())

    if not isinstance(username, str) or not username.strip():
        return LoginResult(success=False, reason="invalid_credentials")

    if not isinstance(password, str) or not password:
        return LoginResult(success=False, reason="invalid_credentials")

    if session_lifetime.total_seconds() <= 0:
        raise ValueError("Session lifetime must be positive.")

    user = session.scalar(
        select(User).where(User.username == username)
    )

    if user is None:
        record_audit_event(
            session=session,
            event_type="auth.login_failed",
            entity_type="user",
            details={"reason": "invalid_credentials"},
            success=False,
        )
        return LoginResult(success=False, reason="invalid_credentials")

    if not user.is_active:
        record_audit_event(
            session=session,
            actor_user_id=user.id,
            event_type="auth.login_rejected",
            entity_type="user",
            entity_id=user.id,
            details={"reason": "inactive_account"},
            success=False,
        )
        return LoginResult(success=False, reason="invalid_credentials")

    if user.locked_until is not None:
        locked_until = _normalise_datetime(user.locked_until)

        if locked_until > current_time:
            record_audit_event(
                session=session,
                actor_user_id=user.id,
                event_type="auth.login_rejected",
                entity_type="user",
                entity_id=user.id,
                details={"reason": "account_locked"},
                success=False,
            )
            return LoginResult(success=False, reason="account_locked")

        # Previous lockout has expired.
        user.locked_until = None
        user.failed_login_attempts = 0

    if not verify_password(password, user.password_hash):
        user.failed_login_attempts += 1

        record_audit_event(
            session=session,
            actor_user_id=user.id,
            event_type="auth.login_failed",
            entity_type="user",
            entity_id=user.id,
            details={
                "reason": "invalid_credentials",
                "failed_attempts": user.failed_login_attempts,
            },
            success=False,
        )

        if user.failed_login_attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
            user.locked_until = (
                current_time + ACCOUNT_LOCKOUT_DURATION
            )

            record_audit_event(
                session=session,
                actor_user_id=user.id,
                event_type="auth.account_locked",
                entity_type="user",
                entity_id=user.id,
                details={
                    "duration_minutes": 15,
                    "failed_attempts": user.failed_login_attempts,
                },
                success=False,
            )

            return LoginResult(
                success=False,
                reason="account_locked",
            )

        return LoginResult(
            success=False,
            reason="invalid_credentials",
        )

    # Successful authentication.
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = current_time

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    # Return the raw token once. Only its hash is stored.
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(
        raw_token.encode("utf-8")
    ).hexdigest()

    user_session = UserSession(
        user_id=user.id,
        token_hash=token_hash,
        created_at=current_time,
        last_seen_at=current_time,
        expires_at=current_time + session_lifetime,
    )

    session.add(user_session)

    record_audit_event(
        session=session,
        actor_user_id=user.id,
        event_type="auth.login_succeeded",
        entity_type="user",
        entity_id=user.id,
        success=True,
    )

    return LoginResult(
        success=True,
        user_id=user.id,
        session_token=raw_token,
        must_change_password=user.must_change_password,
    )

def _hash_session_token(raw_token: str) -> str:
    """Hash a raw session token before database lookup."""

    return hashlib.sha256(
        raw_token.encode("utf-8")
    ).hexdigest()


def get_authenticated_user(
    session: Session,
    raw_token: str,
    now: datetime | None = None,
) -> User | None:
    """Return the authenticated user for a valid session token."""

    if not isinstance(raw_token, str) or not raw_token:
        return None

    current_time = _normalise_datetime(now or utc_now())
    token_hash = _hash_session_token(raw_token)

    user_session = session.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_hash
        )
    )

    if user_session is None:
        return None

    if user_session.revoked_at is not None:
        return None

    if _normalise_datetime(user_session.expires_at) <= current_time:
        return None

    user = session.get(User, user_session.user_id)

    if user is None or not user.is_active:
        user_session.revoked_at = current_time

        record_audit_event(
            session=session,
            actor_user_id=user_session.user_id,
            event_type="auth.session_rejected",
            entity_type="session",
            entity_id=user_session.id,
            details={"reason": "inactive_or_missing_user"},
            success=False,
        )
        return None

    user_session.last_seen_at = current_time

    return user


def logout_user(
    session: Session,
    raw_token: str,
    now: datetime | None = None,
) -> bool:
    """Revoke a session token and record the logout event."""

    if not isinstance(raw_token, str) or not raw_token:
        return False

    current_time = _normalise_datetime(now or utc_now())
    token_hash = _hash_session_token(raw_token)

    user_session = session.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_hash
        )
    )

    if user_session is None or user_session.revoked_at is not None:
        return False

    user_session.revoked_at = current_time

    record_audit_event(
        session=session,
        actor_user_id=user_session.user_id,
        event_type="auth.logout",
        entity_type="session",
        entity_id=user_session.id,
        success=True,
    )

    return True

MINIMUM_PASSWORD_LENGTH = 12
MAXIMUM_PASSWORD_LENGTH = 1024


def change_user_password(
    session: Session,
    user_id: str,
    current_password: str,
    new_password: str,
    now: datetime | None = None,
) -> bool:
    """
    Change a user's password after verifying their current password.

    Supports both ordinary and forced password changes.
    Revokes all active sessions after a successful change.

    The caller is responsible for committing or rolling back.
    """

    if not isinstance(new_password, str):
        raise ValueError("New password must be text.")

    if not MINIMUM_PASSWORD_LENGTH <= len(new_password) <= MAXIMUM_PASSWORD_LENGTH:
        raise ValueError(
            f"New password must contain between "
            f"{MINIMUM_PASSWORD_LENGTH} and {MAXIMUM_PASSWORD_LENGTH} characters."
        )

    if not isinstance(current_password, str) or not current_password:
        return False

    if not isinstance(user_id, str) or not user_id:
        return False

    current_time = _normalise_datetime(now or utc_now())

    user = session.get(User, user_id)

    if user is None or not user.is_active:
        return False

    if not verify_password(current_password, user.password_hash):
        record_audit_event(
            session=session,
            actor_user_id=user.id,
            event_type="auth.password_change_failed",
            entity_type="user",
            entity_id=user.id,
            details={"reason": "invalid_current_password"},
            success=False,
        )
        return False

    if verify_password(new_password, user.password_hash):
        raise ValueError(
            "New password must be different from the current password."
        )

    forced_change = user.must_change_password

    user.password_hash = hash_password(new_password)
    user.password_changed_at = current_time
    user.must_change_password = False
    user.failed_login_attempts = 0
    user.locked_until = None

    active_sessions = session.scalars(
        select(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
    ).all()

    for user_session in active_sessions:
        user_session.revoked_at = current_time

    record_audit_event(
        session=session,
        actor_user_id=user.id,
        event_type="auth.password_changed",
        entity_type="user",
        entity_id=user.id,
        details={
            "sessions_revoked": len(active_sessions),
            "forced_change": forced_change,
        },
        success=True,
    )

    return True

