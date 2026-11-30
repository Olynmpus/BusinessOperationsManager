import re

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from src.database.models import Client, Contact, User
from src.security.audit_service import record_audit_event
from src.security.permission_service import require_permission


CLIENT_EDITABLE_FIELDS = {
    "client_type",
    "legal_name",
    "trading_name",
    "country_code",
    "business_identifier",
    "identifier_type",
    "email",
    "phone",
    "website",
    "billing_address",
    "notes",
}

CONTACT_EDITABLE_FIELDS = {
    "first_name",
    "last_name",
    "job_title",
    "email",
    "phone",
    "is_primary",
    "notes",
}


def _acquire_write_lock(session: Session, actor_user_id: str) -> None:
    """Acquire SQLite's writer lock before changing client records."""
    if session.get_bind().dialect.name != "sqlite":
        raise RuntimeError("Client management currently requires SQLite.")

    session.execute(
        update(User)
        .where(User.id == actor_user_id)
        .values(is_active=User.is_active)
    )


def _authorise(
    session: Session,
    actor_user_id: str,
    permission_code: str,
    write: bool = False,
) -> None:
    if write:
        _acquire_write_lock(session, actor_user_id)

    require_permission(session, actor_user_id, permission_code)


def _validate_text(
    value: str | None,
    field_name: str,
    maximum: int,
    required: bool = False,
) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{field_name} is required.")
        return None

    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text.")

    value = value.strip()

    if not value and required:
        raise ValueError(f"{field_name} is required.")

    if len(value) > maximum:
        raise ValueError(
            f"{field_name} must not exceed {maximum} characters."
        )

    return value or None


def _validate_email(value: str | None) -> str | None:
    value = _validate_text(value, "Email", 254)

    if value is not None and not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        value,
    ):
        raise ValueError("Email address is not valid.")

    return value


def _validate_website(value: str | None) -> str | None:
    value = _validate_text(value, "Website", 255)

    if value is not None and not re.fullmatch(
        r"https?://[^/\s]+\.[^/\s]+(?:/.*)?",
        value,
        flags=re.IGNORECASE,
    ):
        raise ValueError("Website must start with http:// or https://.")

    return value


def _validate_country_code(value: str | None) -> str:
    value = _validate_text(
        value,
        "Country code",
        2,
        required=True,
    )

    value = value.upper()

    if not re.fullmatch(r"[A-Z]{2}", value):
        raise ValueError(
            "Country code must be a two-letter ISO-style code, "
            "such as AU or US."
        )

    return value


def _validate_address(value: dict | None) -> dict | None:
    if value is None:
        return None

    if not isinstance(value, dict):
        raise ValueError("Billing address must be an object.")

    validated = {}

    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(
                "Billing address field names must be text."
            )

        if not isinstance(item, str):
            raise ValueError(
                "Billing address values must be text."
            )

        key = key.strip()
        item = item.strip()

        if len(key) > 100 or len(item) > 255:
            raise ValueError("Billing address fields are too long.")

        if item:
            validated[key] = item

    return validated or None


def _validate_client_values(values: dict) -> dict:
    validated = {}

    for field, value in values.items():
        if field == "client_type":
            value = _validate_text(
                value, "Client type", 20, required=True
            )
            if value not in {"organisation", "individual"}:
                raise ValueError(
                    "Client type must be organisation or individual."
                )
            validated[field] = value

        elif field == "legal_name":
            validated[field] = _validate_text(
                value, "Client name", 200, required=True
            )

        elif field == "trading_name":
            validated[field] = _validate_text(
                value, "Trading name", 200
            )

        elif field == "country_code":
            validated[field] = _validate_country_code(value)

        elif field == "business_identifier":
            validated[field] = _validate_text(
                value, "Business identifier", 100
            )

        elif field == "identifier_type":
            validated[field] = _validate_text(
                value, "Identifier type", 50
            )

        elif field == "email":
            validated[field] = _validate_email(value)

        elif field == "phone":
            validated[field] = _validate_text(value, "Phone", 50)

        elif field == "website":
            validated[field] = _validate_website(value)

        elif field == "billing_address":
            validated[field] = _validate_address(value)

        elif field == "notes":
            validated[field] = _validate_text(value, "Notes", 5000)

    return validated


def _validate_contact_values(values: dict) -> dict:
    validated = {}

    for field, value in values.items():
        if field == "first_name":
            validated[field] = _validate_text(
                value, "First name", 100, required=True
            )

        elif field == "last_name":
            validated[field] = _validate_text(
                value, "Last name", 100, required=True
            )

        elif field == "job_title":
            validated[field] = _validate_text(
                value, "Job title", 150
            )

        elif field == "email":
            validated[field] = _validate_email(value)

        elif field == "phone":
            validated[field] = _validate_text(value, "Phone", 50)

        elif field == "is_primary":
            if not isinstance(value, bool):
                raise ValueError("Primary contact flag must be true or false.")
            validated[field] = value

        elif field == "notes":
            validated[field] = _validate_text(value, "Notes", 5000)

    return validated


def _check_identifier_pair(values: dict) -> None:
    identifier = values.get("business_identifier")
    identifier_type = values.get("identifier_type")

    if bool(identifier) != bool(identifier_type):
        raise ValueError(
            "Business identifier and identifier type must be supplied together."
        )


def _get_client_record(
    session: Session,
    client_id: str,
) -> Client | None:
    return session.get(Client, client_id)


def _get_contact_record(
    session: Session,
    contact_id: str,
) -> Contact | None:
    return session.get(Contact, contact_id)


def _set_primary_contact(
    session: Session,
    client_id: str,
    contact_id: str,
) -> None:
    session.query(Contact).filter(
        Contact.client_id == client_id,
        Contact.id != contact_id,
        Contact.is_primary.is_(True),
    ).update(
        {Contact.is_primary: False},
        synchronize_session="fetch",
    )


# ---------------------------------------------------------------------
# Client operations
# ---------------------------------------------------------------------

def create_client(
    session: Session,
    actor_user_id: str,
    client_type: str,
    legal_name: str,
    country_code: str,
    trading_name: str | None = None,
    business_identifier: str | None = None,
    identifier_type: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    website: str | None = None,
    billing_address: dict | None = None,
    notes: str | None = None,
) -> Client:
    """Create a client record."""
    _authorise(
        session,
        actor_user_id,
        "contacts.create",
        write=True,
    )

    values = _validate_client_values({
        "client_type": client_type,
        "legal_name": legal_name,
        "country_code": country_code,
        "trading_name": trading_name,
        "business_identifier": business_identifier,
        "identifier_type": identifier_type,
        "email": email,
        "phone": phone,
        "website": website,
        "billing_address": billing_address,
        "notes": notes,
    })

    _check_identifier_pair(values)

    client = Client(
        **values,
        created_by_user_id=actor_user_id,
    )

    session.add(client)
    session.flush()

    record_audit_event(
        session,
        event_type="client.created",
        entity_type="client",
        entity_id=client.id,
        actor_user_id=actor_user_id,
        details={
            "client_type": client.client_type,
            "country_code": client.country_code,
        },
    )

    return client


def get_client(
    session: Session,
    actor_user_id: str,
    client_id: str,
) -> Client | None:
    """Retrieve one client."""
    _authorise(session, actor_user_id, "contacts.view")
    return _get_client_record(session, client_id)


def list_clients(
    session: Session,
    actor_user_id: str,
    country_code: str | None = None,
    client_type: str | None = None,
) -> list[Client]:
    """Return clients, optionally filtered by country and type."""
    _authorise(session, actor_user_id, "contacts.view")

    statement = select(Client).order_by(Client.legal_name)

    if country_code is not None:
        statement = statement.where(
            Client.country_code == _validate_country_code(country_code)
        )

    if client_type is not None:
        if client_type not in {"organisation", "individual"}:
            raise ValueError(
                "Client type must be organisation or individual."
            )
        statement = statement.where(Client.client_type == client_type)

    return list(session.scalars(statement).all())


def update_client(
    session: Session,
    actor_user_id: str,
    client_id: str,
    **changes,
) -> Client:
    """Update supplied client fields."""
    _authorise(
        session,
        actor_user_id,
        "contacts.edit",
        write=True,
    )

    if not changes:
        raise ValueError("At least one client field must be supplied.")

    unknown_fields = set(changes) - CLIENT_EDITABLE_FIELDS
    if unknown_fields:
        raise ValueError(
            "Unsupported client fields: "
            + ", ".join(sorted(unknown_fields))
        )

    client = _get_client_record(session, client_id)
    if client is None:
        raise ValueError("Client was not found.")

    if (
        changes.get("client_type") == "individual"
        and client.client_type != "individual"
    ):
        existing_contacts = session.scalar(
            select(func.count())
            .select_from(Contact)
            .where(Contact.client_id == client_id)
        )
        if existing_contacts:
            raise ValueError(
                "Client type cannot be changed to individual while contacts are attached."
            )

    values = _validate_client_values(changes)

    resulting_values = {
        field: getattr(client, field)
        for field in ("business_identifier", "identifier_type")
    }
    resulting_values.update(values)
    _check_identifier_pair(resulting_values)

    for field, value in values.items():
        setattr(client, field, value)

    session.flush()

    record_audit_event(
        session,
        event_type="client.updated",
        entity_type="client",
        entity_id=client.id,
        actor_user_id=actor_user_id,
        details={"updated_fields": sorted(values)},
    )

    return client


def delete_client(
    session: Session,
    actor_user_id: str,
    client_id: str,
) -> None:
    """Delete a client only when it has no contacts."""
    _authorise(
        session,
        actor_user_id,
        "contacts.delete",
        write=True,
    )

    client = _get_client_record(session, client_id)
    if client is None:
        raise ValueError("Client was not found.")

    contact_count = session.scalar(
        select(func.count())
        .select_from(Contact)
        .where(Contact.client_id == client_id)
    )

    if contact_count:
        raise ValueError(
            "Client cannot be deleted while contacts are attached."
        )

    record_audit_event(
        session,
        event_type="client.deleted",
        entity_type="client",
        entity_id=client.id,
        actor_user_id=actor_user_id,
        details={"legal_name": client.legal_name},
    )

    session.delete(client)
    session.flush()


# ---------------------------------------------------------------------
# Contact operations
# ---------------------------------------------------------------------

def create_contact(
    session: Session,
    actor_user_id: str,
    client_id: str,
    first_name: str,
    last_name: str,
    job_title: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    is_primary: bool = False,
    notes: str | None = None,
) -> Contact:
    """Create a contact associated with a client."""
    _authorise(
        session,
        actor_user_id,
        "contacts.create",
        write=True,
    )

    client = _get_client_record(session, client_id)
    if client is None:
        raise ValueError("Client was not found.")

    if client.client_type != "organisation":
        raise ValueError(
            "Contacts can only be added to organisation clients."
        )

    values = _validate_contact_values({
        "first_name": first_name,
        "last_name": last_name,
        "job_title": job_title,
        "email": email,
        "phone": phone,
        "is_primary": is_primary,
        "notes": notes,
    })

    contact = Contact(
        client_id=client_id,
        **values,
    )

    session.add(contact)
    session.flush()

    if contact.is_primary:
        _set_primary_contact(session, client_id, contact.id)

    record_audit_event(
        session,
        event_type="contact.created",
        entity_type="contact",
        entity_id=contact.id,
        actor_user_id=actor_user_id,
        details={
            "client_id": client_id,
            "is_primary": contact.is_primary,
        },
    )

    return contact


def get_contact(
    session: Session,
    actor_user_id: str,
    contact_id: str,
) -> Contact | None:
    """Retrieve one contact."""
    _authorise(session, actor_user_id, "contacts.view")
    return _get_contact_record(session, contact_id)


def list_contacts(
    session: Session,
    actor_user_id: str,
    client_id: str,
) -> list[Contact]:
    """Return contacts belonging to a client."""
    _authorise(session, actor_user_id, "contacts.view")

    if _get_client_record(session, client_id) is None:
        raise ValueError("Client was not found.")

    statement = (
        select(Contact)
        .where(Contact.client_id == client_id)
        .order_by(Contact.is_primary.desc(), Contact.last_name, Contact.first_name)
    )

    return list(session.scalars(statement).all())


def update_contact(
    session: Session,
    actor_user_id: str,
    contact_id: str,
    **changes,
) -> Contact:
    """Update supplied contact fields."""
    _authorise(
        session,
        actor_user_id,
        "contacts.edit",
        write=True,
    )

    if not changes:
        raise ValueError("At least one contact field must be supplied.")

    unknown_fields = set(changes) - CONTACT_EDITABLE_FIELDS
    if unknown_fields:
        raise ValueError(
            "Unsupported contact fields: "
            + ", ".join(sorted(unknown_fields))
        )

    contact = _get_contact_record(session, contact_id)
    if contact is None:
        raise ValueError("Contact was not found.")

    values = _validate_contact_values(changes)

    for field, value in values.items():
        setattr(contact, field, value)

    session.flush()

    if contact.is_primary:
        _set_primary_contact(
            session,
            contact.client_id,
            contact.id,
        )

    record_audit_event(
        session,
        event_type="contact.updated",
        entity_type="contact",
        entity_id=contact.id,
        actor_user_id=actor_user_id,
        details={"updated_fields": sorted(values)},
    )

    return contact


def delete_contact(
    session: Session,
    actor_user_id: str,
    contact_id: str,
) -> None:
    """Delete a contact."""
    _authorise(
        session,
        actor_user_id,
        "contacts.delete",
        write=True,
    )

    contact = _get_contact_record(session, contact_id)
    if contact is None:
        raise ValueError("Contact was not found.")

    record_audit_event(
        session,
        event_type="contact.deleted",
        entity_type="contact",
        entity_id=contact.id,
        actor_user_id=actor_user_id,
        details={"client_id": contact.client_id},
    )

    session.delete(contact)
    session.flush()

