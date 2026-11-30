from sqlalchemy.orm import Session

from src.database.models import AuditEvent


def record_audit_event(
    session: Session,
    event_type: str,
    entity_type: str,
    entity_id: str | None = None,
    actor_user_id: str | None = None,
    details: dict | None = None,
    success: bool = True,
) -> AuditEvent:
    """Add an audit event to the caller's current transaction."""

    if not event_type.strip():
        raise ValueError("event_type must not be empty")

    if not entity_type.strip():
        raise ValueError("entity_type must not be empty")

    event = AuditEvent(
        actor_user_id=actor_user_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
        success=success,
    )

    session.add(event)
    return event
