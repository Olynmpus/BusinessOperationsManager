import re
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.database.models import (
    Client,
    Engagement,
    EngagementFundTransaction,
    ParticipantPayment,
    User,
    utc_now,
)
from src.security.audit_service import record_audit_event
from src.security.permission_service import require_permission


ENGAGEMENT_STATUSES = {
    "planning", "active", "completed", "cancelled"
}
FUND_TRANSACTION_TYPES = {
    "funding_received", "funds_returned"
}
PAYMENT_SOURCES = {"business_held", "client_direct"}
PAYMENT_STATUSES = {
    "planned", "authorised", "paid", "cancelled"
}

ENGAGEMENT_EDITABLE_FIELDS = {
    "reference", "name", "description", "start_date",
    "end_date", "agreed_budget", "budget_currency",
    "status", "notes",
}

PAYMENT_EDITABLE_FIELDS = {
    "status", "payment_reference", "evidence_reference", "notes",
}


def _acquire_write_lock(session: Session, actor_user_id: str) -> None:
    if session.get_bind().dialect.name != "sqlite":
        raise RuntimeError("Engagement management currently requires SQLite.")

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


def _text(
    value: str | None,
    field: str,
    maximum: int,
    required: bool = False,
) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"{field} is required.")
        return None

    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")

    value = value.strip()

    if not value and required:
        raise ValueError(f"{field} is required.")

    if len(value) > maximum:
        raise ValueError(f"{field} must not exceed {maximum} characters.")

    return value or None


def _currency(value: str) -> str:
    value = _text(value, "Currency", 3, required=True).upper()
    if not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError("Currency must be a three-letter code, such as AUD or USD.")
    return value


def _amount(value: int, field: str = "Amount") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive integer in minor units.")
    return value


def _validate_date_range(start_date, end_date) -> None:
    if start_date is not None and not isinstance(start_date, datetime):
        raise ValueError("Start date must be a datetime value.")
    if end_date is not None and not isinstance(end_date, datetime):
        raise ValueError("End date must be a datetime value.")
    if start_date and end_date and end_date < start_date:
        raise ValueError("End date cannot be before start date.")


def _get_engagement(session: Session, engagement_id: str):
    return session.get(Engagement, engagement_id)


def _get_payment(session: Session, payment_id: str):
    return session.get(ParticipantPayment, payment_id)


def _balance_rows(session: Session, engagement_id: str) -> dict:
    """Calculate business-held balances by currency."""
    balances = {}

    transactions = session.scalars(
        select(EngagementFundTransaction).where(
            EngagementFundTransaction.engagement_id == engagement_id
        )
    ).all()

    payments = session.scalars(
        select(ParticipantPayment).where(
            ParticipantPayment.engagement_id == engagement_id,
            ParticipantPayment.payment_source == "business_held",
            ParticipantPayment.status.in_(["authorised", "paid"]),
        )
    ).all()

    def row(currency):
        return balances.setdefault(currency, {
            "received": 0,
            "returned": 0,
            "reserved": 0,
            "paid": 0,
            "available": 0,
        })

    for transaction in transactions:
        values = row(transaction.currency)
        if transaction.transaction_type == "funding_received":
            values["received"] += transaction.amount_minor_units
        elif transaction.transaction_type == "funds_returned":
            values["returned"] += transaction.amount_minor_units

    for payment in payments:
        values = row(payment.currency)
        if payment.status == "authorised":
            values["reserved"] += payment.amount_minor_units
        elif payment.status == "paid":
            values["paid"] += payment.amount_minor_units

    for values in balances.values():
        values["available"] = (
            values["received"]
            - values["returned"]
            - values["reserved"]
            - values["paid"]
        )

    return balances


def _available_funds(
    session: Session,
    engagement_id: str,
    currency: str,
    exclude_payment_id: str | None = None,
) -> int:
    balances = _balance_rows(session, engagement_id)
    available = balances.get(currency, {}).get("available", 0)

    # When changing an existing payment, release its current reservation
    # temporarily before checking the proposed status or amount.
    if exclude_payment_id:
        current = _get_payment(session, exclude_payment_id)
        if (
            current
            and current.payment_source == "business_held"
            and current.currency == currency
            and current.status in {"authorised", "paid"}
        ):
            available += current.amount_minor_units

    return available


# ---------------------------------------------------------------------
# Engagements
# ---------------------------------------------------------------------

def create_engagement(
    session: Session,
    actor_user_id: str,
    client_id: str,
    reference: str,
    name: str,
    description: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    agreed_budget: int | None = None,
    budget_currency: str = "AUD",
    status: str = "planning",
    notes: str | None = None,
) -> Engagement:
    _authorise(session, actor_user_id, "engagements.create", write=True)

    if session.get(Client, client_id) is None:
        raise ValueError("Client was not found.")

    reference = _text(reference, "Reference", 50, required=True)
    name = _text(name, "Engagement name", 200, required=True)
    description = _text(description, "Description", 5000)
    notes = _text(notes, "Notes", 5000)

    _validate_date_range(start_date, end_date)

    if agreed_budget is not None:
        if isinstance(agreed_budget, bool) or not isinstance(agreed_budget, int) or agreed_budget < 0:
            raise ValueError("Agreed budget must be a non-negative integer in minor units.")

    budget_currency = _currency(budget_currency)

    if status not in ENGAGEMENT_STATUSES:
        raise ValueError("Invalid engagement status.")

    engagement = Engagement(
        client_id=client_id,
        reference=reference,
        name=name,
        description=description,
        start_date=start_date,
        end_date=end_date,
        agreed_budget=agreed_budget,
        budget_currency=budget_currency,
        status=status,
        notes=notes,
        created_by_user_id=actor_user_id,
    )
    session.add(engagement)
    session.flush()

    record_audit_event(
        session,
        event_type="engagement.created",
        entity_type="engagement",
        entity_id=engagement.id,
        actor_user_id=actor_user_id,
        details={"reference": reference, "client_id": client_id},
    )
    return engagement


def get_engagement(
    session: Session, actor_user_id: str, engagement_id: str
) -> Engagement | None:
    _authorise(session, actor_user_id, "engagements.view")
    return _get_engagement(session, engagement_id)


def list_engagements(
    session: Session,
    actor_user_id: str,
    client_id: str | None = None,
    status: str | None = None,
) -> list[Engagement]:
    _authorise(session, actor_user_id, "engagements.view")

    statement = select(Engagement).order_by(Engagement.name)

    if client_id is not None:
        statement = statement.where(Engagement.client_id == client_id)

    if status is not None:
        if status not in ENGAGEMENT_STATUSES:
            raise ValueError("Invalid engagement status.")
        statement = statement.where(Engagement.status == status)

    return list(session.scalars(statement).all())


def update_engagement(
    session: Session,
    actor_user_id: str,
    engagement_id: str,
    **changes,
) -> Engagement:
    _authorise(session, actor_user_id, "engagements.edit", write=True)

    if not changes:
        raise ValueError("At least one engagement field must be supplied.")

    unknown = set(changes) - ENGAGEMENT_EDITABLE_FIELDS
    if unknown:
        raise ValueError("Unsupported fields: " + ", ".join(sorted(unknown)))

    engagement = _get_engagement(session, engagement_id)
    if engagement is None:
        raise ValueError("Engagement was not found.")

    values = dict(changes)

    if "reference" in values:
        values["reference"] = _text(values["reference"], "Reference", 50, True)
    if "name" in values:
        values["name"] = _text(values["name"], "Engagement name", 200, True)
    if "description" in values:
        values["description"] = _text(values["description"], "Description", 5000)
    if "notes" in values:
        values["notes"] = _text(values["notes"], "Notes", 5000)
    if "budget_currency" in values:
        values["budget_currency"] = _currency(values["budget_currency"])
    if "agreed_budget" in values and values["agreed_budget"] is not None:
        budget = values["agreed_budget"]
        if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
            raise ValueError("Agreed budget must be a non-negative integer in minor units.")
    if "status" in values and values["status"] not in ENGAGEMENT_STATUSES:
        raise ValueError("Invalid engagement status.")

    start = values.get("start_date", engagement.start_date)
    end = values.get("end_date", engagement.end_date)
    _validate_date_range(start, end)

    for field, value in values.items():
        setattr(engagement, field, value)

    session.flush()
    record_audit_event(
        session,
        event_type="engagement.updated",
        entity_type="engagement",
        entity_id=engagement.id,
        actor_user_id=actor_user_id,
        details={"updated_fields": sorted(values)},
    )
    return engagement


def delete_engagement(
    session: Session, actor_user_id: str, engagement_id: str
) -> None:
    _authorise(session, actor_user_id, "engagements.delete", write=True)

    engagement = _get_engagement(session, engagement_id)
    if engagement is None:
        raise ValueError("Engagement was not found.")

    has_transactions = session.scalar(
        select(EngagementFundTransaction.id)
        .where(EngagementFundTransaction.engagement_id == engagement_id)
        .limit(1)
    )
    has_payments = session.scalar(
        select(ParticipantPayment.id)
        .where(ParticipantPayment.engagement_id == engagement_id)
        .limit(1)
    )

    if has_transactions or has_payments:
        raise ValueError(
            "Engagement cannot be deleted while funding or participant payment records exist. "
            "Change its status to cancelled or completed instead."
        )

    record_audit_event(
        session,
        event_type="engagement.deleted",
        entity_type="engagement",
        entity_id=engagement.id,
        actor_user_id=actor_user_id,
        details={"reference": engagement.reference},
    )
    session.delete(engagement)
    session.flush()


# ---------------------------------------------------------------------
# Funding transactions
# ---------------------------------------------------------------------

def record_fund_transaction(
    session: Session,
    actor_user_id: str,
    engagement_id: str,
    transaction_type: str,
    amount_minor_units: int,
    currency: str,
    transaction_date: datetime | None = None,
    payment_reference: str | None = None,
    evidence_reference: str | None = None,
    notes: str | None = None,
) -> EngagementFundTransaction:
    _authorise(session, actor_user_id, "engagements.edit", write=True)

    if _get_engagement(session, engagement_id) is None:
        raise ValueError("Engagement was not found.")
    if transaction_type not in FUND_TRANSACTION_TYPES:
        raise ValueError("Transaction type must be funding_received or funds_returned.")

    amount_minor_units = _amount(amount_minor_units)
    currency = _currency(currency)
    transaction_date = transaction_date or utc_now()

    if not isinstance(transaction_date, datetime):
        raise ValueError("Transaction date must be a datetime value.")

    if transaction_type == "funds_returned":
        available = _available_funds(session, engagement_id, currency)
        if amount_minor_units > available:
            raise ValueError("Cannot return more funds than are currently available.")

    transaction = EngagementFundTransaction(
        engagement_id=engagement_id,
        transaction_type=transaction_type,
        amount_minor_units=amount_minor_units,
        currency=currency,
        transaction_date=transaction_date,
        payment_reference=_text(payment_reference, "Payment reference", 150),
        evidence_reference=_text(evidence_reference, "Evidence reference", 500),
        notes=_text(notes, "Notes", 5000),
        created_by_user_id=actor_user_id,
    )
    session.add(transaction)
    session.flush()

    record_audit_event(
        session,
        event_type="engagement.funding_recorded",
        entity_type="engagement_fund_transaction",
        entity_id=transaction.id,
        actor_user_id=actor_user_id,
        details={
            "engagement_id": engagement_id,
            "transaction_type": transaction_type,
            "amount_minor_units": amount_minor_units,
            "currency": currency,
        },
    )
    return transaction


def list_fund_transactions(
    session: Session, actor_user_id: str, engagement_id: str
) -> list[EngagementFundTransaction]:
    _authorise(session, actor_user_id, "engagements.view")

    if _get_engagement(session, engagement_id) is None:
        raise ValueError("Engagement was not found.")

    statement = (
        select(EngagementFundTransaction)
        .where(EngagementFundTransaction.engagement_id == engagement_id)
        .order_by(EngagementFundTransaction.transaction_date)
    )
    return list(session.scalars(statement).all())


def get_funding_balances(
    session: Session, actor_user_id: str, engagement_id: str
) -> dict:
    _authorise(session, actor_user_id, "engagements.view")

    if _get_engagement(session, engagement_id) is None:
        raise ValueError("Engagement was not found.")

    return _balance_rows(session, engagement_id)


# ---------------------------------------------------------------------
# Participant payments
# ---------------------------------------------------------------------

def create_participant_payment(
    session: Session,
    actor_user_id: str,
    engagement_id: str,
    participant_reference: str,
    payment_source: str,
    amount_minor_units: int,
    currency: str,
    notes: str | None = None,
) -> ParticipantPayment:
    _authorise(session, actor_user_id, "engagements.edit", write=True)

    if _get_engagement(session, engagement_id) is None:
        raise ValueError("Engagement was not found.")
    if payment_source not in PAYMENT_SOURCES:
        raise ValueError("Payment source must be business_held or client_direct.")

    participant_reference = _text(
        participant_reference, "Participant reference", 100, True
    )
    amount_minor_units = _amount(amount_minor_units)
    currency = _currency(currency)

    payment = ParticipantPayment(
        engagement_id=engagement_id,
        participant_reference=participant_reference,
        payment_source=payment_source,
        amount_minor_units=amount_minor_units,
        currency=currency,
        status="planned",
        notes=_text(notes, "Notes", 5000),
        created_by_user_id=actor_user_id,
    )
    session.add(payment)
    session.flush()

    record_audit_event(
        session,
        event_type="participant_payment.created",
        entity_type="participant_payment",
        entity_id=payment.id,
        actor_user_id=actor_user_id,
        details={
            "engagement_id": engagement_id,
            "payment_source": payment_source,
            "amount_minor_units": amount_minor_units,
            "currency": currency,
        },
    )
    return payment


def list_participant_payments(
    session: Session, actor_user_id: str, engagement_id: str
) -> list[ParticipantPayment]:
    _authorise(session, actor_user_id, "engagements.view")

    if _get_engagement(session, engagement_id) is None:
        raise ValueError("Engagement was not found.")

    statement = (
        select(ParticipantPayment)
        .where(ParticipantPayment.engagement_id == engagement_id)
        .order_by(ParticipantPayment.created_at)
    )
    return list(session.scalars(statement).all())


def update_participant_payment(
    session: Session,
    actor_user_id: str,
    payment_id: str,
    **changes,
) -> ParticipantPayment:
    _authorise(session, actor_user_id, "engagements.edit", write=True)

    if not changes:
        raise ValueError("At least one payment field must be supplied.")

    unknown = set(changes) - PAYMENT_EDITABLE_FIELDS
    if unknown:
        raise ValueError("Unsupported fields: " + ", ".join(sorted(unknown)))

    payment = _get_payment(session, payment_id)
    if payment is None:
        raise ValueError("Participant payment was not found.")

    values = dict(changes)

    if "status" in values:
        new_status = values["status"]
        if new_status not in PAYMENT_STATUSES:
            raise ValueError("Invalid participant payment status.")

        allowed_transitions = {
            "planned": {"authorised", "paid", "cancelled"},
            "authorised": {"paid", "cancelled"},
            "paid": set(),
            "cancelled": set(),
        }
        if new_status != payment.status and new_status not in allowed_transitions[payment.status]:
            raise ValueError("That payment status change is not allowed.")

        if (
            payment.payment_source == "business_held"
            and new_status in {"authorised", "paid"}
            and payment.status not in {"authorised", "paid"}
        ):
            available = _available_funds(
                session, payment.engagement_id, payment.currency
            )
            if payment.amount_minor_units > available:
                raise ValueError("Insufficient available business-held funds.")

        if (
            payment.payment_source == "business_held"
            and new_status in {"authorised", "paid"}
            and payment.status in {"authorised", "paid"}
            and payment.status != new_status
        ):
            # Existing reservation is already included in the balance.
            pass

        if new_status == "authorised" and payment.status == "planned":
            payment.authorised_at = utc_now()
        if new_status == "paid":
            payment.paid_at = utc_now()

    for field in ("payment_reference", "evidence_reference", "notes"):
        if field in values:
            maximum = {
                "payment_reference": 150,
                "evidence_reference": 500,
                "notes": 5000,
            }[field]
            values[field] = _text(values[field], field.replace("_", " ").title(), maximum)

    for field, value in values.items():
        setattr(payment, field, value)

    session.flush()
    record_audit_event(
        session,
        event_type="participant_payment.updated",
        entity_type="participant_payment",
        entity_id=payment.id,
        actor_user_id=actor_user_id,
        details={"updated_fields": sorted(values)},
    )
    return payment
