import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.database.models import (
    AuditEvent,
    Base,
    Client,
    Contact,
    Permission,
    User,
    UserPermission,
)
from src.security.client_service import (
    create_client,
    create_contact,
    delete_client,
    delete_contact,
    get_client,
    get_contact,
    list_clients,
    list_contacts,
    update_client,
    update_contact,
)
from src.security.permission_service import PermissionDenied


CLIENT_PERMISSIONS = [
    "contacts.view",
    "contacts.create",
    "contacts.edit",
    "contacts.delete",
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_user(db, username="testuser", permissions=None, active=True):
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
        CLIENT_PERMISSIONS if permissions is None else permissions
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
                reason="Client service test",
            )
        )

    db.flush()
    return user


def make_client(db, user, **overrides):
    values = {
        "client_type": "organisation",
        "legal_name": "Example Research Organisation",
        "country_code": "AU",
        "trading_name": "Example Research",
        "business_identifier": "123456789",
        "identifier_type": "ABN",
        "email": "contact@example.com",
        "phone": "0400000000",
        "website": "https://example.com",
        "billing_address": {
            "street": "1 Example Street",
            "suburb": "Sydney",
            "state": "NSW",
            "postcode": "2000",
            "country": "Australia",
        },
        "notes": "Example client notes",
    }
    values.update(overrides)
    return create_client(db, user.id, **values)


def make_contact(db, user, client, **overrides):
    values = {
        "first_name": "Jane",
        "last_name": "Smith",
        "job_title": "Research Director",
        "email": "jane@example.com",
        "phone": "0412345678",
        "is_primary": False,
        "notes": "Primary project contact",
    }
    values.update(overrides)

    return create_contact(
        db,
        user.id,
        client.id,
        **values,
    )


# ---------------------------------------------------------------------
# Client creation and retrieval
# ---------------------------------------------------------------------

def test_create_client_and_audit(db):
    user = make_user(db)
    client = make_client(db, user)

    assert client.client_type == "organisation"
    assert client.legal_name == "Example Research Organisation"
    assert client.country_code == "AU"
    assert client.trading_name == "Example Research"
    assert client.business_identifier == "123456789"
    assert client.identifier_type == "ABN"
    assert client.email == "contact@example.com"
    assert client.created_by_user_id == user.id

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "client.created",
            AuditEvent.entity_id == client.id,
        )
    )

    assert event is not None
    assert event.actor_user_id == user.id
    assert event.entity_type == "client"
    assert event.details["country_code"] == "AU"


def test_create_individual_client_without_business_identifier(db):
    user = make_user(db)

    client = make_client(
        db,
        user,
        client_type="individual",
        legal_name="Alex Example",
        country_code="US",
        trading_name=None,
        business_identifier=None,
        identifier_type=None,
        email="alex@example.com",
    )

    assert client.client_type == "individual"
    assert client.legal_name == "Alex Example"
    assert client.country_code == "US"
    assert client.business_identifier is None


def test_get_client_returns_existing_client(db):
    user = make_user(db)
    client = make_client(db, user)

    result = get_client(db, user.id, client.id)

    assert result is not None
    assert result.id == client.id


def test_get_client_returns_none_for_unknown_id(db):
    user = make_user(db)

    assert get_client(db, user.id, "missing-id") is None


def test_list_clients_returns_clients_by_legal_name(db):
    user = make_user(db)

    make_client(db, user, legal_name="Zulu Organisation")
    make_client(db, user, legal_name="Alpha Organisation")

    clients = list_clients(db, user.id)

    assert [client.legal_name for client in clients] == [
        "Alpha Organisation",
        "Zulu Organisation",
    ]


def test_list_clients_filters_by_country_and_type(db):
    user = make_user(db)

    make_client(db, user, legal_name="Australian Organisation")
    make_client(
        db,
        user,
        legal_name="US Individual",
        client_type="individual",
        country_code="US",
        business_identifier=None,
        identifier_type=None,
    )

    australian = list_clients(db, user.id, country_code="au")
    individuals = list_clients(
        db,
        user.id,
        client_type="individual",
    )

    assert len(australian) == 1
    assert australian[0].country_code == "AU"
    assert len(individuals) == 1
    assert individuals[0].legal_name == "US Individual"


# ---------------------------------------------------------------------
# Client validation
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "client_type",
    ["company", "person", "", None],
)
def test_invalid_client_type_is_rejected(db, client_type):
    user = make_user(db)

    with pytest.raises(ValueError, match="Client type"):
        make_client(db, user, client_type=client_type)


def test_client_name_is_required(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="Client name"):
        make_client(db, user, legal_name="   ")


def test_client_name_length_is_validated(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="200 characters"):
        make_client(db, user, legal_name="x" * 201)


@pytest.mark.parametrize(
    "country_code",
    ["A", "AUS", "1U", "", None],
)
def test_invalid_country_code_is_rejected(db, country_code):
    user = make_user(db)

    with pytest.raises(ValueError, match="Country code"):
        make_client(db, user, country_code=country_code)


@pytest.mark.parametrize(
    "email",
    [
        "not-an-email",
        "missing-domain@",
        "@example.com",
        "two@@example.com",
    ],
)
def test_invalid_client_email_is_rejected(db, email):
    user = make_user(db)

    with pytest.raises(ValueError, match="Email"):
        make_client(db, user, email=email)


@pytest.mark.parametrize(
    "website",
    [
        "example.com",
        "ftp://example.com",
        "https://",
        "https://no spaces.com",
    ],
)
def test_invalid_client_website_is_rejected(db, website):
    user = make_user(db)

    with pytest.raises(ValueError, match="Website"):
        make_client(db, user, website=website)


@pytest.mark.parametrize(
    "address",
    [
        "1 Example Street",
        {"street": 123},
        {"": "Example"},
        {"street": "x" * 256},
    ],
)
def test_invalid_billing_address_is_rejected(db, address):
    user = make_user(db)

    with pytest.raises(ValueError, match="Billing address"):
        make_client(db, user, billing_address=address)


def test_identifier_and_type_must_be_supplied_together(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="must be supplied together"):
        make_client(
            db,
            user,
            business_identifier="123456789",
            identifier_type=None,
        )


def test_optional_client_fields_can_be_blank(db):
    user = make_user(db)

    client = make_client(
        db,
        user,
        trading_name=" ",
        business_identifier=None,
        identifier_type=None,
        email=" ",
        phone=" ",
        website=None,
        billing_address={},
        notes=" ",
    )

    assert client.trading_name is None
    assert client.business_identifier is None
    assert client.identifier_type is None
    assert client.email is None
    assert client.phone is None
    assert client.website is None
    assert client.billing_address is None
    assert client.notes is None


# ---------------------------------------------------------------------
# Client updates and deletion
# ---------------------------------------------------------------------

def test_update_client_changes_supplied_fields_and_audits(db):
    user = make_user(db)
    client = make_client(db, user)

    updated = update_client(
        db,
        user.id,
        client.id,
        legal_name="Updated Organisation",
        email="updated@example.com",
    )

    assert updated.id == client.id
    assert updated.legal_name == "Updated Organisation"
    assert updated.email == "updated@example.com"
    assert updated.country_code == "AU"

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "client.updated",
            AuditEvent.entity_id == client.id,
        )
    )

    assert event is not None
    assert event.details["updated_fields"] == ["email", "legal_name"]


def test_update_client_can_clear_optional_fields(db):
    user = make_user(db)
    client = make_client(db, user)

    updated = update_client(
        db,
        user.id,
        client.id,
        trading_name=None,
        business_identifier=None,
        identifier_type=None,
        email=None,
        website=None,
        billing_address=None,
    )

    assert updated.trading_name is None
    assert updated.business_identifier is None
    assert updated.identifier_type is None
    assert updated.email is None
    assert updated.website is None
    assert updated.billing_address is None


def test_update_client_rejects_unknown_fields(db):
    user = make_user(db)
    client = make_client(db, user)

    with pytest.raises(ValueError, match="Unsupported client fields"):
        update_client(
            db,
            user.id,
            client.id,
            created_by_user_id="someone-else",
        )


def test_update_client_requires_at_least_one_field(db):
    user = make_user(db)
    client = make_client(db, user)

    with pytest.raises(ValueError, match="At least one"):
        update_client(db, user.id, client.id)


def test_update_client_requires_existing_client(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="Client was not found"):
        update_client(
            db,
            user.id,
            "missing-id",
            legal_name="Updated",
        )


def test_delete_client_without_contacts(db):
    user = make_user(db)
    client = make_client(db, user)

    delete_client(db, user.id, client.id)

    assert db.get(Client, client.id) is None

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "client.deleted",
            AuditEvent.entity_id == client.id,
        )
    )
    assert event is not None


def test_delete_client_with_contacts_is_rejected(db):
    user = make_user(db)
    client = make_client(db, user)
    make_contact(db, user, client)

    with pytest.raises(ValueError, match="contacts are attached"):
        delete_client(db, user.id, client.id)

    assert db.get(Client, client.id) is not None


def test_client_cannot_be_changed_to_individual_with_contacts(db):
    user = make_user(db)
    client = make_client(db, user)
    make_contact(db, user, client)

    with pytest.raises(ValueError, match="contacts are attached"):
        update_client(
            db,
            user.id,
            client.id,
            client_type="individual",
        )


# ---------------------------------------------------------------------
# Contact creation and retrieval
# ---------------------------------------------------------------------

def test_create_contact_and_audit(db):
    user = make_user(db)
    client = make_client(db, user)

    contact = make_contact(db, user, client)

    assert contact.client_id == client.id
    assert contact.first_name == "Jane"
    assert contact.last_name == "Smith"
    assert contact.email == "jane@example.com"

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "contact.created",
            AuditEvent.entity_id == contact.id,
        )
    )

    assert event is not None
    assert event.actor_user_id == user.id
    assert event.details["client_id"] == client.id


def test_contact_cannot_be_created_for_individual_client(db):
    user = make_user(db)
    client = make_client(
        db,
        user,
        client_type="individual",
        business_identifier=None,
        identifier_type=None,
    )

    with pytest.raises(ValueError, match="organisation clients"):
        make_contact(db, user, client)


def test_contact_requires_existing_client(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="Client was not found"):
        create_contact(
            db,
            user.id,
            "missing-id",
            first_name="Jane",
            last_name="Smith",
        )


def test_get_contact_returns_existing_contact(db):
    user = make_user(db)
    client = make_client(db, user)
    contact = make_contact(db, user, client)

    result = get_contact(db, user.id, contact.id)

    assert result is not None
    assert result.id == contact.id


def test_get_contact_returns_none_for_unknown_id(db):
    user = make_user(db)

    assert get_contact(db, user.id, "missing-id") is None


def test_list_contacts_returns_contacts_for_client(db):
    user = make_user(db)
    client = make_client(db, user)

    make_contact(db, user, client, first_name="Zoe")
    make_contact(db, user, client, first_name="Amy", is_primary=True)

    contacts = list_contacts(db, user.id, client.id)

    assert len(contacts) == 2
    assert contacts[0].first_name == "Amy"
    assert contacts[0].is_primary is True


def test_list_contacts_rejects_unknown_client(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="Client was not found"):
        list_contacts(db, user.id, "missing-id")


# ---------------------------------------------------------------------
# Contact validation, primary contact and updates
# ---------------------------------------------------------------------

def test_only_one_primary_contact_per_client(db):
    user = make_user(db)
    client = make_client(db, user)

    first = make_contact(
        db, user, client, first_name="First", is_primary=True
    )
    second = make_contact(
        db, user, client, first_name="Second", is_primary=True
    )

    db.flush()

    assert db.get(Contact, first.id).is_primary is False
    assert db.get(Contact, second.id).is_primary is True


def test_update_contact_can_make_it_primary(db):
    user = make_user(db)
    client = make_client(db, user)

    first = make_contact(db, user, client, is_primary=True)
    second = make_contact(db, user, client)

    update_contact(
        db,
        user.id,
        second.id,
        is_primary=True,
    )

    assert db.get(Contact, first.id).is_primary is False
    assert db.get(Contact, second.id).is_primary is True


def test_update_contact_changes_supplied_fields_and_audits(db):
    user = make_user(db)
    client = make_client(db, user)
    contact = make_contact(db, user, client)

    updated = update_contact(
        db,
        user.id,
        contact.id,
        first_name="Janet",
        job_title="Chief Research Officer",
    )

    assert updated.first_name == "Janet"
    assert updated.job_title == "Chief Research Officer"
    assert updated.last_name == "Smith"

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "contact.updated",
            AuditEvent.entity_id == contact.id,
        )
    )

    assert event is not None
    assert event.details["updated_fields"] == [
        "first_name",
        "job_title",
    ]


def test_update_contact_rejects_unknown_fields(db):
    user = make_user(db)
    client = make_client(db, user)
    contact = make_contact(db, user, client)

    with pytest.raises(ValueError, match="Unsupported contact fields"):
        update_contact(
            db,
            user.id,
            contact.id,
            client_id="another-client",
        )


def test_update_contact_requires_at_least_one_field(db):
    user = make_user(db)
    client = make_client(db, user)
    contact = make_contact(db, user, client)

    with pytest.raises(ValueError, match="At least one"):
        update_contact(db, user.id, contact.id)


def test_update_contact_requires_existing_contact(db):
    user = make_user(db)

    with pytest.raises(ValueError, match="Contact was not found"):
        update_contact(
            db,
            user.id,
            "missing-id",
            first_name="Updated",
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("first_name", " "),
        ("last_name", " "),
        ("email", "invalid-email"),
        ("phone", "x" * 51),
        ("job_title", "x" * 151),
    ],
)
def test_invalid_contact_fields_are_rejected(db, field, value):
    user = make_user(db)
    client = make_client(db, user)

    with pytest.raises(ValueError):
        make_contact(db, user, client, **{field: value})


def test_delete_contact_and_audit(db):
    user = make_user(db)
    client = make_client(db, user)
    contact = make_contact(db, user, client)

    delete_contact(db, user.id, contact.id)

    assert db.get(Contact, contact.id) is None

    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == "contact.deleted",
            AuditEvent.entity_id == contact.id,
        )
    )
    assert event is not None


# ---------------------------------------------------------------------
# Permissions and transaction behaviour
# ---------------------------------------------------------------------

def test_create_client_requires_create_permission(db):
    user = make_user(db, permissions=["contacts.view"])

    with pytest.raises(PermissionDenied):
        make_client(db, user)


def test_get_client_requires_view_permission(db):
    user = make_user(db, permissions=["contacts.create"])

    with pytest.raises(PermissionDenied):
        get_client(db, user.id, "missing-id")


def test_update_client_requires_edit_permission(db):
    owner = make_user(db, "owner")
    viewer = make_user(db, "viewer", permissions=["contacts.view"])
    client = make_client(db, owner)

    with pytest.raises(PermissionDenied):
        update_client(
            db,
            viewer.id,
            client.id,
            legal_name="Unauthorised",
        )


def test_delete_client_requires_delete_permission(db):
    owner = make_user(db, "owner")
    viewer = make_user(db, "viewer", permissions=["contacts.view"])
    client = make_client(db, owner)

    with pytest.raises(PermissionDenied):
        delete_client(db, viewer.id, client.id)


def test_inactive_user_cannot_access_clients(db):
    inactive = make_user(db, "inactive", active=False)

    with pytest.raises(PermissionDenied):
        list_clients(db, inactive.id)


def test_create_client_does_not_commit_transaction():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as setup_session:
            user = make_user(setup_session, "owner")
            user_id = user.id
            setup_session.commit()

        with Session(engine) as session:
            create_client(
                session,
                user_id,
                client_type="organisation",
                legal_name="Uncommitted Client",
                country_code="AU",
            )
            session.rollback()

        with Session(engine) as verification_session:
            assert verification_session.scalar(
                select(Client)
            ) is None

            assert verification_session.scalar(
                select(AuditEvent).where(
                    AuditEvent.event_type == "client.created"
                )
            ) is None

    finally:
        engine.dispose()
