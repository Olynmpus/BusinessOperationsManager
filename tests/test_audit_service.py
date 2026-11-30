import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import AuditEvent, Base, User
from src.security.audit_service import record_audit_event


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def test_record_audit_event_adds_event_to_session(db):
    event = record_audit_event(
        session=db,
        actor_user_id=None,
        event_type="document.created",
        entity_type="document",
        entity_id="DOC-001",
    )

    assert event in db
    assert event.event_type == "document.created"
    assert event.entity_type == "document"
    assert event.entity_id == "DOC-001"


def test_audit_event_stores_structured_details(db):
    details = {
        "filename": "report.pdf",
        "module": "documents",
    }

    event = record_audit_event(
        session=db,
        event_type="document.uploaded",
        entity_type="document",
        details=details,
    )

    assert event.details == details


def test_failed_operation_can_be_recorded(db):
    event = record_audit_event(
        session=db,
        event_type="permission.denied",
        entity_type="document",
        entity_id="DOC-001",
        success=False,
    )

    assert event.success is False


def test_audit_event_is_persisted_when_caller_commits(db):
    record_audit_event(
        session=db,
        event_type="user.login",
        entity_type="user",
        entity_id="USER-001",
    )

    db.commit()

    events = db.scalars(select(AuditEvent)).all()

    assert len(events) == 1
    assert events[0].event_type == "user.login"


def test_audit_service_does_not_commit_automatically(db):
    record_audit_event(
        session=db,
        event_type="user.updated",
        entity_type="user",
        entity_id="USER-001",
    )

    db.rollback()

    events = db.scalars(select(AuditEvent)).all()

    assert len(events) == 0


@pytest.mark.parametrize(
    ("event_type", "entity_type"),
    [
        ("", "document"),
        ("document.created", ""),
    ],
)
def test_empty_event_or_entity_type_is_rejected(
    db, event_type, entity_type
):
    with pytest.raises(ValueError):
        record_audit_event(
            session=db,
            event_type=event_type,
            entity_type=entity_type,
        )
