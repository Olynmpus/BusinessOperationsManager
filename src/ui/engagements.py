from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

import streamlit as st
from sqlalchemy import select

from src.database.models import Client
from src.database.session import get_session
from src.security.engagement_service import (
    ENGAGEMENT_STATUSES,
    FUND_TRANSACTION_TYPES,
    PAYMENT_SOURCES,
    PAYMENT_STATUSES,
    create_engagement,
    create_participant_payment,
    get_funding_balances,
    list_engagements,
    list_fund_transactions,
    list_participant_payments,
    record_fund_transaction,
    update_engagement,
    update_participant_payment,
)
from src.security.permission_service import (
    PermissionDenied,
    has_permission,
)


def _minor_digits(currency):
    zero_decimal = {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF",
                    "KRW", "PYG", "RWF", "UGX", "VND", "VUV", "XAF",
                    "XOF", "XPF"}
    three_decimal = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}

    currency = currency.strip().upper()

    if currency in zero_decimal:
        return 0
    if currency in three_decimal:
        return 3
    return 2


def _to_minor_units(amount, currency):
    try:
        value = Decimal(str(amount))
        multiplier = Decimal(10) ** _minor_digits(currency)
        minor = value * multiplier

        if minor != minor.to_integral_value():
            raise ValueError(
                f"{currency} supports {_minor_digits(currency)} decimal places."
            )

        return int(minor)
    except (InvalidOperation, TypeError):
        raise ValueError("Enter a valid monetary amount.")


def _from_minor_units(amount, currency):
    digits = _minor_digits(currency)
    value = Decimal(amount) / (Decimal(10) ** digits)
    return f"{currency} {value:,.{digits}f}"


def _run_operation(success_message, operation):
    try:
        with get_session() as session:
            try:
                operation(session)
                session.commit()
            except Exception:
                session.rollback()
                raise

        st.success(success_message)
        st.rerun()

    except (ValueError, RuntimeError, PermissionDenied) as error:
        st.error(str(error))
    except Exception:
        st.error(
            "The operation failed. The transaction was rolled back. "
            "Check the application logs."
        )


def _load_permissions(actor_user_id):
    with get_session() as session:
        return {
            permission: has_permission(
                session, actor_user_id, permission
            )
            for permission in (
                "engagements.view",
                "engagements.create",
                "engagements.edit",
                "engagements.delete",
            )
        }


def _load_clients():
    with get_session() as session:
        records = session.scalars(
            select(Client).order_by(Client.legal_name)
        ).all()

        return [
            {
                "id": client.id,
                "name": client.legal_name,
                "type": client.client_type,
                "country": client.country_code,
            }
            for client in records
        ]


def _load_engagements(actor_user_id):
    with get_session() as session:
        records = list_engagements(session, actor_user_id)

        clients = {
            client.id: client.legal_name
            for client in session.scalars(select(Client)).all()
        }

        return [
            {
                "id": item.id,
                "client_id": item.client_id,
                "client_name": clients.get(item.client_id, "Unknown client"),
                "reference": item.reference,
                "name": item.name,
                "description": item.description or "",
                "start_date": item.start_date,
                "end_date": item.end_date,
                "agreed_budget": item.agreed_budget,
                "budget_currency": item.budget_currency,
                "status": item.status,
                "notes": item.notes or "",
            }
            for item in records
        ]


def _load_financial_records(actor_user_id, engagement_id):
    with get_session() as session:
        balances = get_funding_balances(
            session, actor_user_id, engagement_id
        )
        transactions = list_fund_transactions(
            session, actor_user_id, engagement_id
        )
        payments = list_participant_payments(
            session, actor_user_id, engagement_id
        )

        transaction_rows = [
            {
                "Date": item.transaction_date.strftime("%Y-%m-%d"),
                "Type": item.transaction_type.replace("_", " ").title(),
                "Amount": _from_minor_units(
                    item.amount_minor_units, item.currency
                ),
                "Reference": item.payment_reference or "",
                "Evidence": item.evidence_reference or "",
                "Notes": item.notes or "",
            }
            for item in transactions
        ]

        payment_rows = [
            {
                "Participant": item.participant_reference,
                "Source": item.payment_source.replace("_", " ").title(),
                "Amount": _from_minor_units(
                    item.amount_minor_units, item.currency
                ),
                "Status": item.status.title(),
                "Payment reference": item.payment_reference or "",
                "Evidence": item.evidence_reference or "",
                "Notes": item.notes or "",
                "id": item.id,
            }
            for item in payments
        ]

        return balances, transaction_rows, payment_rows


def _date_as_datetime(value):
    return datetime.combine(value, time.min) if value else None


def _show_create_engagement(actor_user_id, clients):
    st.subheader("Create engagement")

    if not clients:
        st.info("Add a client before creating an engagement.")
        return

    client_options = {
        item["id"]: (
            f'{item["name"]} ({item["country"]})'
        )
        for item in clients
    }

    with st.form("create_engagement_form"):
        client_id = st.selectbox(
            "Client *",
            options=list(client_options),
            format_func=lambda value: client_options[value],
        )
        reference = st.text_input(
            "Engagement reference *",
            max_chars=50,
        )
        name = st.text_input(
            "Engagement name *",
            max_chars=200,
        )
        description = st.text_area(
            "Description",
            max_chars=5000,
        )

        col1, col2 = st.columns(2)
        with col1:
            has_start = st.checkbox("Record start date")
            start_date = (
                st.date_input("Start date", value=date.today())
                if has_start else None
            )
        with col2:
            has_end = st.checkbox("Record end date")
            end_date = (
                st.date_input("End date", value=date.today())
                if has_end else None
            )

        col1, col2 = st.columns(2)
        with col1:
            has_budget = st.checkbox("Record agreed budget")
            budget = (
                st.number_input(
                    "Agreed budget",
                    min_value=0.0,
                    value=0.0,
                    step=100.0,
                )
                if has_budget else None
            )
        with col2:
            budget_currency = st.text_input(
                "Budget currency",
                value="AUD",
                max_chars=3,
            )

        status = st.selectbox(
            "Status",
            options=sorted(ENGAGEMENT_STATUSES),
            format_func=lambda value: value.title(),
        )
        notes = st.text_area("Notes", max_chars=5000)

        submitted = st.form_submit_button(
            "Create engagement",
            type="primary",
        )

    if submitted:
        try:
            agreed_budget = (
                _to_minor_units(budget, budget_currency)
                if has_budget else None
            )
        except ValueError as error:
            st.error(str(error))
            return

        _run_operation(
            "Engagement created.",
            lambda session: create_engagement(
                session=session,
                actor_user_id=actor_user_id,
                client_id=client_id,
                reference=reference,
                name=name,
                description=description or None,
                start_date=_date_as_datetime(start_date),
                end_date=_date_as_datetime(end_date),
                agreed_budget=agreed_budget,
                budget_currency=budget_currency,
                status=status,
                notes=notes or None,
            ),
        )


def _show_edit_engagement(actor_user_id, engagement):
    st.subheader("Engagement details")

    with st.form(f'edit_engagement_{engagement["id"]}'):
        reference = st.text_input(
            "Reference",
            value=engagement["reference"],
            max_chars=50,
        )
        name = st.text_input(
            "Name",
            value=engagement["name"],
            max_chars=200,
        )
        description = st.text_area(
            "Description",
            value=engagement["description"],
            max_chars=5000,
        )

        start_value = engagement["start_date"]
        end_value = engagement["end_date"]

        has_start = st.checkbox(
            "Record start date",
            value=start_value is not None,
        )
        start_date = (
            st.date_input(
                "Start date",
                value=start_value.date() if start_value else date.today(),
            )
            if has_start else None
        )

        has_end = st.checkbox(
            "Record end date",
            value=end_value is not None,
        )
        end_date = (
            st.date_input(
                "End date",
                value=end_value.date() if end_value else date.today(),
            )
            if has_end else None
        )

        has_budget = st.checkbox(
            "Record agreed budget",
            value=engagement["agreed_budget"] is not None,
        )
        budget_currency = st.text_input(
            "Budget currency",
            value=engagement["budget_currency"],
            max_chars=3,
        )

        existing_budget = engagement["agreed_budget"]
        default_budget = (
            float(
                Decimal(existing_budget)
                / (Decimal(10) ** _minor_digits(budget_currency))
            )
            if existing_budget is not None else 0.0
        )
        budget = (
            st.number_input(
                "Agreed budget",
                min_value=0.0,
                value=default_budget,
                step=100.0,
            )
            if has_budget else None
        )

        status = st.selectbox(
            "Status",
            options=sorted(ENGAGEMENT_STATUSES),
            index=sorted(ENGAGEMENT_STATUSES).index(
                engagement["status"]
            ),
            format_func=lambda value: value.title(),
        )
        notes = st.text_area(
            "Notes",
            value=engagement["notes"],
            max_chars=5000,
        )

        submitted = st.form_submit_button(
            "Save engagement changes",
            type="primary",
        )

    if submitted:
        try:
            agreed_budget = (
                _to_minor_units(budget, budget_currency)
                if has_budget else None
            )
        except ValueError as error:
            st.error(str(error))
            return

        _run_operation(
            "Engagement updated.",
            lambda session: update_engagement(
                session=session,
                actor_user_id=actor_user_id,
                engagement_id=engagement["id"],
                reference=reference,
                name=name,
                description=description or None,
                start_date=_date_as_datetime(start_date),
                end_date=_date_as_datetime(end_date),
                agreed_budget=agreed_budget,
                budget_currency=budget_currency,
                status=status,
                notes=notes or None,
            ),
        )


def _show_funding(actor_user_id, engagement_id):
    st.subheader("Funding")

    with st.expander("Record funding received or returned"):
        with st.form(f"funding_form_{engagement_id}"):
            transaction_type = st.selectbox(
                "Transaction type",
                options=sorted(FUND_TRANSACTION_TYPES),
                format_func=lambda value: value.replace("_", " ").title(),
            )
            amount = st.number_input(
                "Amount",
                min_value=0.0,
                value=0.0,
                step=100.0,
            )
            currency = st.text_input(
                "Currency",
                value="AUD",
                max_chars=3,
            )
            transaction_date = st.date_input(
                "Transaction date",
                value=date.today(),
            )
            payment_reference = st.text_input(
                "Payment reference",
                max_chars=150,
            )
            evidence_reference = st.text_input(
                "Evidence reference",
                max_chars=500,
                help="For example, a receipt or bank statement filename.",
            )
            notes = st.text_area("Notes", max_chars=5000)

            submitted = st.form_submit_button(
                "Record transaction",
                type="primary",
            )

        if submitted:
            try:
                minor_units = _to_minor_units(amount, currency)
            except ValueError as error:
                st.error(str(error))
                return

            _run_operation(
                "Funding transaction recorded.",
                lambda session: record_fund_transaction(
                    session=session,
                    actor_user_id=actor_user_id,
                    engagement_id=engagement_id,
                    transaction_type=transaction_type,
                    amount_minor_units=minor_units,
                    currency=currency,
                    transaction_date=_date_as_datetime(
                        transaction_date
                    ),
                    payment_reference=payment_reference or None,
                    evidence_reference=evidence_reference or None,
                    notes=notes or None,
                ),
            )


def _show_payments(actor_user_id, engagement_id, payment_rows):
    st.subheader("Participant payments")

    with st.expander("Add participant payment"):
        with st.form(f"create_payment_{engagement_id}"):
            participant_reference = st.text_input(
                "Participant reference *",
                max_chars=100,
                help="Use a reference rather than unnecessary personal details.",
            )
            payment_source = st.selectbox(
                "Payment source",
                options=sorted(PAYMENT_SOURCES),
                format_func=lambda value: value.replace("_", " ").title(),
            )
            amount = st.number_input(
                "Amount",
                min_value=0.0,
                value=0.0,
                step=50.0,
            )
            currency = st.text_input(
                "Currency",
                value="AUD",
                max_chars=3,
            )
            notes = st.text_area("Notes", max_chars=5000)

            submitted = st.form_submit_button(
                "Add payment",
                type="primary",
            )

        if submitted:
            try:
                minor_units = _to_minor_units(amount, currency)
            except ValueError as error:
                st.error(str(error))
                return

            _run_operation(
                "Participant payment added.",
                lambda session: create_participant_payment(
                    session=session,
                    actor_user_id=actor_user_id,
                    engagement_id=engagement_id,
                    participant_reference=participant_reference,
                    payment_source=payment_source,
                    amount_minor_units=minor_units,
                    currency=currency,
                    notes=notes or None,
                ),
            )

    if not payment_rows:
        st.info("No participant payments have been recorded.")
        return

    st.dataframe(
        [
            {key: value for key, value in item.items() if key != "id"}
            for item in payment_rows
        ],
        use_container_width=True,
        hide_index=True,
    )

    payment_options = {
        item["id"]: (
            f'{item["Participant"]} — {item["Amount"]} '
            f'({item["Status"]})'
        )
        for item in payment_rows
    }

    selected_id = st.selectbox(
        "Select payment to update",
        options=list(payment_options),
        format_func=lambda value: payment_options[value],
        key=f"selected_payment_{engagement_id}",
    )
    selected = next(
        item for item in payment_rows if item["id"] == selected_id
    )

    with st.form(f"update_payment_{selected_id}"):
        status = st.selectbox(
            "Payment status",
            options=sorted(PAYMENT_STATUSES),
            index=sorted(PAYMENT_STATUSES).index(
                selected["Status"].lower()
            ),
            format_func=lambda value: value.title(),
        )
        payment_reference = st.text_input(
            "Payment reference",
            value=selected["Payment reference"],
            max_chars=150,
        )
        evidence_reference = st.text_input(
            "Evidence reference",
            value=selected["Evidence"],
            max_chars=500,
        )
        notes = st.text_area(
            "Notes",
            value=selected["Notes"],
            max_chars=5000,
        )

        submitted = st.form_submit_button(
            "Save payment update",
            type="primary",
        )

    if submitted:
        _run_operation(
            "Participant payment updated.",
            lambda session: update_participant_payment(
                session=session,
                actor_user_id=actor_user_id,
                payment_id=selected_id,
                status=status,
                payment_reference=payment_reference or None,
                evidence_reference=evidence_reference or None,
                notes=notes or None,
            ),
        )


def show_engagements(actor_user_id):
    st.title("Engagements")
    st.caption(
        "Manage client engagements, funding and participant payments."
    )

    try:
        permissions = _load_permissions(actor_user_id)

        if not permissions["engagements.view"]:
            st.error("You are not authorised to view engagements.")
            return

        clients = _load_clients()
        engagements = _load_engagements(actor_user_id)

    except Exception:
        st.error("Engagement records could not be loaded.")
        return

    st.subheader("Engagement register")

    if engagements:
        st.dataframe(
            [
                {
                    "Reference": item["reference"],
                    "Engagement": item["name"],
                    "Client": item["client_name"],
                    "Status": item["status"].title(),
                    "Budget": (
                        _from_minor_units(
                            item["agreed_budget"],
                            item["budget_currency"],
                        )
                        if item["agreed_budget"] is not None
                        else "Not recorded"
                    ),
                }
                for item in engagements
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No engagements have been created yet.")

    if permissions["engagements.create"]:
        with st.expander("Create a new engagement"):
            _show_create_engagement(actor_user_id, clients)

    if not engagements:
        return

    engagement_options = {
        item["id"]: (
            f'{item["reference"]} — {item["name"]} '
            f'({item["client_name"]})'
        )
        for item in engagements
    }

    selected_id = st.selectbox(
        "Select an engagement",
        options=list(engagement_options),
        format_func=lambda value: engagement_options[value],
        key="selected_engagement",
    )
    selected = next(
        item for item in engagements if item["id"] == selected_id
    )

    st.divider()
    st.subheader(selected["name"])
    st.caption(
        f'{selected["reference"]} · {selected["client_name"]} · '
        f'{selected["status"].title()}'
    )

    if permissions["engagements.edit"]:
        with st.expander("Edit engagement details"):
            _show_edit_engagement(actor_user_id, selected)

    try:
        balances, transactions, payments = _load_financial_records(
            actor_user_id, selected_id
        )
    except Exception:
        st.error("Financial records could not be loaded.")
        return

    st.subheader("Funding balances")

    if balances:
        st.dataframe(
            [
                {
                    "Currency": currency,
                    "Received": _from_minor_units(
                        values["received"], currency
                    ),
                    "Returned": _from_minor_units(
                        values["returned"], currency
                    ),
                    "Reserved": _from_minor_units(
                        values["reserved"], currency
                    ),
                    "Paid": _from_minor_units(
                        values["paid"], currency
                    ),
                    "Available": _from_minor_units(
                        values["available"], currency
                    ),
                }
                for currency, values in sorted(balances.items())
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No business-held funding activity has been recorded.")

    if permissions["engagements.edit"]:
        _show_funding(actor_user_id, selected_id)

        st.divider()
        _show_payments(actor_user_id, selected_id, payments)
    else:
        st.subheader("Funding transactions")
        if transactions:
            st.dataframe(
                transactions,
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No funding transactions recorded.")

        st.subheader("Participant payments")
        if payments:
            st.dataframe(
                [
                    {key: value for key, value in item.items()
                     if key != "id"}
                    for item in payments
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No participant payments recorded.")
