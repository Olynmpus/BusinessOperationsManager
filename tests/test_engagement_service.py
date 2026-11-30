import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import (
    AuditEvent,
    Base,
    Client,
    Engagement,
    Permission,
    User,
    UserPermission,
)
from src.security.engagement_service import (
    create_engagement,
    create_participant_payment,
    get_funding_balances,
    record_fund_transaction,
    update_participant_payment,
)
from src.security.permission_service import PermissionDenied


ENGAGEMENT_PERMISSIONS = [
    "engagements.view",
    "engagements.create",
    "engagements.edit",
    "engagements.delete",
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_user(db, permissions=None, active=True):
    user = User(
        username="testuser",
        display_name="Test User",
        password_hash="test-password-hash",
        is_active=active,
        must_change_password=False,
        failed_login_attempts=0,
    )
    db.add(user)
    db.flush()

    granted_codes = (
        ENGAGEMENT_PERMISSIONS if permissions is None else permissions
    )

    for code in granted_codes:
        permission = db.scalar(
            select(Permission).where(Permission.code == code)
        )

        if permission is None:
            module, action = code.split(".", 1)
            permission = Permission(
                code=code,
                module=module,
                action=action,
                description=f"Test permission: {code}",
            )
            db.add(permission)
            db.flush()

        db.add(
            UserPermission(
                user_id=user.id,
                permission_id=permission.id,
                allowed=True,
                reason="Engagement service test",
            )
        )

    db.flush()
    return user


def make_client(db, user):
    client = Client(
        client_type="organisation",
        legal_name="Example Research Organisation",
        country_code="AU",
        created_by_user_id=user.id,
    )
    db.add(client)
    db.flush()
    return client


def make_engagement(db, user, client):
    return create_engagement(
        db,
        user.id,
        client.id,
        reference="STUDY-001",
        name="Participant Research Study",
        budget_currency="AUD",
    )


def make_payment(db, user, engagement, **overrides):
    values = {
        "participant_reference": "PART-001",
        "payment_source": "business_held",
        "amount_minor_units": 2500,
        "currency": "AUD",
    }
    values.update(overrides)

    return create_participant_payment(
        db,
        user.id,
        engagement.id,
        **values,
    )


def receive_funds(db, user, engagement, amount=10000):
    return record_fund_transaction(
        db,
        user.id,
        engagement.id,
        "funding_received",
        amount,
        "AUD",
    )


def test_create_engagement_and_audit(db):
    user = make_user(db)
    client = make_client(db, user)

    engagement = make_engagement(db, user, client)

    assert engagement.reference == "STUDY-001"
    assert engagement.name == "Participant Research Study"
    assert engagement.client_id == client.id
    assert engagement.status == "planning"
    assert engagement.budget_currency == "AUD"

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "engagement.created",
            AuditEvent.entity_id == engagement.id,
        )
    )

    assert event is not None
    assert event.actor_user_id == user.id


def test_create_engagement_rejects_invalid_budget(db):
    user = make_user(db)
    client = make_client(db, user)

    with pytest.raises(ValueError, match="non-negative"):
        create_engagement(
            db,
            user.id,
            client.id,
            reference="STUDY-002",
            name="Invalid Budget Study",
            agreed_budget=-100,
        )


def test_funding_balance_calculation(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    receive_funds(db, user, engagement, 10000)

    record_fund_transaction(
        db,
        user.id,
        engagement.id,
        "funds_returned",
        1500,
        "AUD",
    )

    balances = get_funding_balances(db, user.id, engagement.id)

    assert balances["AUD"]["received"] == 10000
    assert balances["AUD"]["returned"] == 1500
    assert balances["AUD"]["available"] == 8500


def test_authorised_and_paid_payments_reduce_available_funds(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    receive_funds(db, user, engagement, 10000)
    payment = make_payment(
        db, user, engagement, amount_minor_units=4000
    )

    assert get_funding_balances(
        db, user.id, engagement.id
    )["AUD"]["available"] == 10000

    update_participant_payment(
        db, user.id, payment.id, status="authorised"
    )

    balances = get_funding_balances(db, user.id, engagement.id)
    assert balances["AUD"]["reserved"] == 4000
    assert balances["AUD"]["available"] == 6000

    update_participant_payment(
        db, user.id, payment.id, status="paid"
    )

    balances = get_funding_balances(db, user.id, engagement.id)
    assert balances["AUD"]["reserved"] == 0
    assert balances["AUD"]["paid"] == 4000
    assert balances["AUD"]["available"] == 6000


def test_cancelled_authorised_payment_releases_reservation(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    receive_funds(db, user, engagement, 10000)
    payment = make_payment(
        db, user, engagement, amount_minor_units=4000
    )

    update_participant_payment(
        db, user.id, payment.id, status="authorised"
    )
    update_participant_payment(
        db, user.id, payment.id, status="cancelled"
    )

    balances = get_funding_balances(db, user.id, engagement.id)

    assert balances["AUD"]["reserved"] == 0
    assert balances["AUD"]["available"] == 10000


def test_business_held_payment_cannot_exceed_available_funds(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    receive_funds(db, user, engagement, 5000)
    payment = make_payment(
        db, user, engagement, amount_minor_units=6000
    )

    with pytest.raises(ValueError, match="Insufficient"):
        update_participant_payment(
            db, user.id, payment.id, status="authorised"
        )


def test_client_direct_payment_does_not_change_business_balance(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    payment = make_payment(
        db,
        user,
        engagement,
        payment_source="client_direct",
        amount_minor_units=5000,
    )

    update_participant_payment(
        db, user.id, payment.id, status="paid"
    )

    balances = get_funding_balances(db, user.id, engagement.id)

    assert balances == {}


def test_funds_cannot_be_returned_above_available_balance(db):
    user = make_user(db)
    client = make_client(db, user)
    engagement = make_engagement(db, user, client)

    receive_funds(db, user, engagement, 5000)

    with pytest.raises(ValueError, match="more funds"):
        record_fund_transaction(
            db,
            user.id,
            engagement.id,
            "funds_returned",
            6000,
            "AUD",
        )


def test_missing_permission_is_denied(db):
    user = make_user(db, permissions=[])
    client = make_client(db, user)

    with pytest.raises(PermissionDenied):
        create_engagement(
            db,
            user.id,
            client.id,
            reference="STUDY-003",
            name="Unauthorised Study",
        )

