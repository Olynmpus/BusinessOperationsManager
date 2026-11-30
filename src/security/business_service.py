import re

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.database.models import Business, User
from src.security.audit_service import record_audit_event
from src.security.permission_service import require_permission


EDITABLE_FIELDS = {
    "legal_name",
    "trading_name",
    "abn",
    "business_email",
    "phone",
    "website",
    "business_address",
}


def _acquire_write_lock(session: Session, actor_user_id: str) -> None:
    """Acquire SQLite's writer lock before changing the business profile."""
    if session.get_bind().dialect.name != "sqlite":
        raise RuntimeError("Business management currently requires SQLite.")

    session.execute(
        update(User)
        .where(User.id == actor_user_id)
        .values(is_active=User.is_active)
    )


def _authorise_global(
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


def _validate_abn(value: str | None) -> str | None:
    if value is None or value == "":
        return None

    if not isinstance(value, str):
        raise ValueError("ABN must be text.")

    value = re.sub(r"\s+", "", value)

    if not value.isdigit() or len(value) != 11:
        raise ValueError("ABN must contain exactly 11 digits.")

    return value


def _validate_email(value: str | None) -> str | None:
    value = _validate_text(value, "Business email", 254)

    if value is not None and not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        value,
    ):
        raise ValueError("Business email is not valid.")

    return value


def _validate_website(value: str | None) -> str | None:
    value = _validate_text(value, "Website", 255)

    if value is not None and not re.match(
        r"^https?://[^/\s]+\.[^/\s]+",
        value,
        flags=re.IGNORECASE,
    ):
        raise ValueError("Website must start with http:// or https://.")

    return value


def _validate_address(value: dict | None) -> dict | None:
    if value is None:
        return None

    if not isinstance(value, dict):
        raise ValueError("Business address must be an object.")

    validated = {}

    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Business address field names must be text.")

        if not isinstance(item, str):
            raise ValueError("Business address values must be text.")

        key = key.strip()
        item = item.strip()

        if len(key) > 100 or len(item) > 255:
            raise ValueError("Business address fields are too long.")

        if item:
            validated[key] = item

    return validated or None


def _validate_profile_values(values: dict) -> dict:
    validated = {}

    for field, value in values.items():
        if field == "legal_name":
            validated[field] = _validate_text(
                value, "Legal name", 200, required=True
            )
        elif field == "trading_name":
            validated[field] = _validate_text(
                value, "Trading name", 200
            )
        elif field == "abn":
            validated[field] = _validate_abn(value)
        elif field == "business_email":
            validated[field] = _validate_email(value)
        elif field == "phone":
            validated[field] = _validate_text(value, "Phone", 50)
        elif field == "website":
            validated[field] = _validate_website(value)
        elif field == "business_address":
            validated[field] = _validate_address(value)

    return validated


def _get_profile_record(session: Session) -> Business | None:
    return session.scalar(
        select(Business).limit(1)
    )


def create_business(
    session: Session,
    actor_user_id: str,
    legal_name: str,
    trading_name: str | None = None,
    abn: str | None = None,
    business_email: str | None = None,
    phone: str | None = None,
    website: str | None = None,
    business_address: dict | None = None,
) -> Business:
    """Create the application's single sole-trader business profile."""
    _authorise_global(
        session,
        actor_user_id,
        "business.create",
        write=True,
    )

    if _get_profile_record(session) is not None:
        raise ValueError("A business profile already exists.")

    values = _validate_profile_values({
        "legal_name": legal_name,
        "trading_name": trading_name,
        "abn": abn,
        "business_email": business_email,
        "phone": phone,
        "website": website,
        "business_address": business_address,
    })

    business = Business(
        **values,
        created_by_user_id=actor_user_id,
    )

    session.add(business)
    session.flush()

    record_audit_event(
        session,
        event_type="business.created",
        entity_type="business",
        entity_id=business.id,
        actor_user_id=actor_user_id,
        details={
            "legal_name": business.legal_name,
            "entity_type": "sole_trader",
        },
    )

    return business


def get_business(
    session: Session,
    actor_user_id: str,
) -> Business | None:
    """Return the shared business profile, if one has been created."""
    _authorise_global(
        session,
        actor_user_id,
        "business.view",
    )

    return _get_profile_record(session)


def update_business(
    session: Session,
    actor_user_id: str,
    **changes,
) -> Business:
    """Update supplied fields on the shared business profile."""
    _authorise_global(
        session,
        actor_user_id,
        "business.edit",
        write=True,
    )

    if not changes:
        raise ValueError("At least one business field must be supplied.")

    unknown_fields = set(changes) - EDITABLE_FIELDS
    if unknown_fields:
        raise ValueError(
            "Unsupported business fields: "
            + ", ".join(sorted(unknown_fields))
        )

    business = _get_profile_record(session)
    if business is None:
        raise ValueError("A business profile has not been created.")

    values = _validate_profile_values(changes)

    for field, value in values.items():
        setattr(business, field, value)

    session.flush()

    record_audit_event(
        session,
        event_type="business.updated",
        entity_type="business",
        entity_id=business.id,
        actor_user_id=actor_user_id,
        details={
            "updated_fields": sorted(values.keys()),
        },
    )

    return business
