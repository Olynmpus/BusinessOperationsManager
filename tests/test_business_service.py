import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import (
    AuditEvent,
    Base,
    Business,
    Permission,
    User,
    UserPermission,
)
from src.security.business_service import (
    create_business,
    get_business,
    update_business,
)
from src.security.permission_service import PermissionDenied


BUSINESS_PERMISSIONS = [
    "business.view",
    "business.create",
    "business.edit",
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_user(db, username, permissions=None, active=True):
    user = User(
        username=username,
        display_name=username.title(),
        password_hash="test-password-hash",
        is_active=active,
        must_change_password=False,
        failed_login_attempts=0,
    )
    db.add(user)
    db.flush()

    granted_codes = (
        BUSINESS_PERMISSIONS if permissions is None else permissions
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
                reason="Business service test",
            )
        )

    db.flush()
    return user


def make_business(db, user):
    return create_business(
        db,
        user.id,
        legal_name="Example Sole Trader",
        trading_name="Example",
        abn="51824753556",
        business_email="contact@example.com",
        phone="0400000000",
        website="https://example.com",
        business_address={
            "street": "1 Example Street",
            "suburb": "Sydney",
            "state": "NSW",
            "postcode": "2000",
            "country": "Australia",
        },
    )


def test_create_business_profile_and_audit(db):
    user = make_user(db, "owner")

    business = make_business(db, user)

    assert business.legal_name == "Example Sole Trader"
    assert business.trading_name == "Example"
    assert business.abn == "51824753556"
    assert business.business_email == "contact@example.com"
    assert business.phone == "0400000000"
    assert business.website == "https://example.com"
    assert business.business_address["suburb"] == "Sydney"
    assert business.created_by_user_id == user.id

    events = db.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == business.id
        )
    ).all()

    assert len(events) == 1
    assert events[0].event_type == "business.created"
    assert events[0].entity_type == "business"
    assert events[0].actor_user_id == user.id
    assert events[0].details["entity_type"] == "sole_trader"


def test_get_business_returns_none_before_creation(db):
    user = make_user(db, "owner")

    assert get_business(db, user.id) is None


def test_get_business_returns_shared_profile(db):
    owner = make_user(db, "owner")
    another_user = make_user(db, "staff")

    business = make_business(db, owner)

    assert get_business(db, owner.id).id == business.id
    assert get_business(db, another_user.id).id == business.id


def test_second_business_profile_is_rejected(db):
    user = make_user(db, "owner")

    make_business(db, user)

    with pytest.raises(
        ValueError,
        match="business profile already exists",
    ):
        create_business(
            db,
            user.id,
            legal_name="Second Business",
        )


def test_update_business_changes_supplied_fields_and_audits(db):
    user = make_user(db, "owner")
    business = make_business(db, user)

    updated = update_business(
        db,
        user.id,
        legal_name="Updated Legal Name",
        trading_name="Updated Trading Name",
        phone="0412345678",
    )

    assert updated.id == business.id
    assert updated.legal_name == "Updated Legal Name"
    assert updated.trading_name == "Updated Trading Name"
    assert updated.phone == "0412345678"
    assert updated.abn == "51824753556"

    event = db.scalar(
        select(AuditEvent)
        .where(AuditEvent.event_type == "business.updated")
    )

    assert event is not None
    assert event.entity_id == business.id
    assert event.actor_user_id == user.id
    assert event.details["updated_fields"] == [
        "legal_name",
        "phone",
        "trading_name",
    ]


def test_update_can_clear_optional_fields(db):
    user = make_user(db, "owner")
    make_business(db, user)

    updated = update_business(
        db,
        user.id,
        trading_name=None,
        abn=None,
        business_email=None,
        website=None,
        business_address=None,
    )

    assert updated.trading_name is None
    assert updated.abn is None
    assert updated.business_email is None
    assert updated.website is None
    assert updated.business_address is None


@pytest.mark.parametrize(
    "abn",
    [
        "123",
        "1234567890",
        "123456789012",
        "1234567890A",
    ],
)
def test_invalid_abn_is_rejected(db, abn):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="ABN"):
        create_business(
            db,
            user.id,
            legal_name="Example",
            abn=abn,
        )


def test_abn_whitespace_is_normalised(db):
    user = make_user(db, "owner")

    business = create_business(
        db,
        user.id,
        legal_name="Example",
        abn="51 824 753 556",
    )

    assert business.abn == "51824753556"


@pytest.mark.parametrize(
    "email",
    [
        "not-an-email",
        "missing-domain@",
        "@example.com",
        "two@@example.com",
    ],
)
def test_invalid_email_is_rejected(db, email):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="Business email"):
        create_business(
            db,
            user.id,
            legal_name="Example",
            business_email=email,
        )


@pytest.mark.parametrize(
    "website",
    [
        "example.com",
        "ftp://example.com",
        "https://",
        "https://no spaces.com",
    ],
)
def test_invalid_website_is_rejected(db, website):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="Website"):
        create_business(
            db,
            user.id,
            legal_name="Example",
            website=website,
        )


@pytest.mark.parametrize(
    "address",
    [
        "1 Example Street",
        {"street": 123},
        {"": "Example"},
        {"street": "x" * 256},
    ],
)
def test_invalid_address_is_rejected(db, address):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="Business address"):
        create_business(
            db,
            user.id,
            legal_name="Example",
            business_address=address,
        )


def test_legal_name_is_required(db):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="Legal name is required"):
        create_business(
            db,
            user.id,
            legal_name="   ",
        )


def test_legal_name_length_is_validated(db):
    user = make_user(db, "owner")

    with pytest.raises(ValueError, match="200 characters"):
        create_business(
            db,
            user.id,
            legal_name="x" * 201,
        )


def test_create_requires_business_create_permission(db):
    user = make_user(db, "viewer", permissions=["business.view"])

    with pytest.raises(PermissionDenied):
        create_business(
            db,
            user.id,
            legal_name="Example",
        )


def test_get_requires_business_view_permission(db):
    user = make_user(db, "creator", permissions=["business.create"])

    with pytest.raises(PermissionDenied):
        get_business(db, user.id)


def test_update_requires_business_edit_permission(db):
    owner = make_user(db, "owner")
    viewer = make_user(db, "viewer", permissions=["business.view"])

    make_business(db, owner)

    with pytest.raises(PermissionDenied):
        update_business(
            db,
            viewer.id,
            legal_name="Unauthorised Update",
        )


def test_inactive_user_cannot_access_business(db):
    inactive = make_user(db, "inactive", active=False)

    with pytest.raises(PermissionDenied):
        get_business(db, inactive.id)


def test_update_requires_existing_profile(db):
    user = make_user(db, "owner")

    with pytest.raises(
        ValueError,
        match="business profile has not been created",
    ):
        update_business(
            db,
            user.id,
            legal_name="Example",
        )


def test_update_requires_at_least_one_field(db):
    user = make_user(db, "owner")
    make_business(db, user)

    with pytest.raises(ValueError, match="At least one"):
        update_business(db, user.id)


def test_update_rejects_unknown_fields(db):
    user = make_user(db, "owner")
    make_business(db, user)

    with pytest.raises(ValueError, match="Unsupported business fields"):
        update_business(
            db,
            user.id,
            entity_type="company",
        )


def test_create_does_not_commit_transaction():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as setup_session:
            user = make_user(setup_session, "owner")
            user_id = user.id
            setup_session.commit()

        with Session(engine) as session:
            create_business(
                session,
                user_id,
                legal_name="Uncommitted Business",
            )
            session.rollback()

        with Session(engine) as verification_session:
            assert verification_session.scalar(
                select(Business)
            ) is None

        with Session(engine) as verification_session:
            assert verification_session.scalar(
                select(AuditEvent).where(
                    AuditEvent.event_type == "business.created"
                )
            ) is None

    finally:
        engine.dispose()


