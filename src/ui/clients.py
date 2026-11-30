import streamlit as st

from src.database.session import get_session
from src.security.client_service import (
    create_client,
    create_contact,
    delete_client,
    delete_contact,
    list_clients,
    list_contacts,
    update_client,
    update_contact,
)
from src.security.permission_service import (
    PermissionDenied,
    has_permission,
)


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
            permission: has_permission(session, actor_user_id, permission)
            for permission in (
                "contacts.view",
                "contacts.create",
                "contacts.edit",
                "contacts.delete",
            )
        }


def _load_clients(actor_user_id):
    with get_session() as session:
        clients = list_clients(session, actor_user_id)

        return [
            {
                "id": client.id,
                "client_type": client.client_type,
                "legal_name": client.legal_name,
                "trading_name": client.trading_name or "",
                "country_code": client.country_code,
                "email": client.email or "",
                "phone": client.phone or "",
            }
            for client in clients
        ]


def _load_contacts(actor_user_id, client_id):
    with get_session() as session:
        contacts = list_contacts(session, actor_user_id, client_id)

        return [
            {
                "id": contact.id,
                "first_name": contact.first_name,
                "last_name": contact.last_name,
                "job_title": contact.job_title or "",
                "email": contact.email or "",
                "phone": contact.phone or "",
                "is_primary": contact.is_primary,
                "notes": contact.notes or "",
            }
            for contact in contacts
        ]


def _address_value(address, key):
    return address.get(key, "") if isinstance(address, dict) else ""


def _client_form(actor_user_id, client=None, can_create=False, can_edit=False):
    creating = client is None

    if creating and not can_create:
        st.info("You do not have permission to create clients.")
        return

    if not creating and not can_edit:
        st.info("You have read-only access to this client.")
        return

    address = client.get("billing_address", {}) if client else {}

    with st.form("client_form_create" if creating else f"client_form_{client['id']}"):
        client_type = st.selectbox(
            "Client type",
            options=["organisation", "individual"],
            format_func=lambda value: (
                "Organisation" if value == "organisation" else "Individual"
            ),
            index=(
                0 if creating or client["client_type"] == "organisation" else 1
            ),
        )

        legal_name = st.text_input(
            "Legal name *",
            value=client["legal_name"] if client else "",
            max_chars=200,
        )

        trading_name = st.text_input(
            "Trading name",
            value=client["trading_name"] if client else "",
            max_chars=200,
        )

        country_code = st.text_input(
            "Country code *",
            value=client["country_code"] if client else "AU",
            max_chars=2,
            help="Two-letter country code, for example AU or US.",
        )

        st.subheader("Business identifier")
        identifier_type = st.text_input(
            "Identifier type",
            value=client["identifier_type"] if client else "",
            max_chars=50,
            help="For example ABN, EIN, Company Number. Leave both identifier fields blank if not applicable.",
        )

        business_identifier = st.text_input(
            "Business identifier",
            value=client["business_identifier"] if client else "",
            max_chars=100,
        )

        st.subheader("Contact details")
        email = st.text_input(
            "Email",
            value=client["email"] if client else "",
            max_chars=254,
        )

        phone = st.text_input(
            "Phone",
            value=client["phone"] if client else "",
            max_chars=50,
        )

        website = st.text_input(
            "Website",
            value=client["website"] if client else "",
            max_chars=255,
            help="Include https:// or http://.",
        )

        st.subheader("Billing address")
        address_line_1 = st.text_input(
            "Address line 1",
            value=_address_value(address, "address_line_1"),
            max_chars=255,
        )

        address_line_2 = st.text_input(
            "Address line 2",
            value=_address_value(address, "address_line_2"),
            max_chars=255,
        )

        col1, col2 = st.columns(2)

        with col1:
            suburb = st.text_input(
                "City / suburb",
                value=_address_value(address, "suburb"),
                max_chars=255,
            )
            state = st.text_input(
                "State / region",
                value=_address_value(address, "state"),
                max_chars=255,
            )

        with col2:
            postcode = st.text_input(
                "Postcode",
                value=_address_value(address, "postcode"),
                max_chars=255,
            )
            address_country = st.text_input(
                "Address country",
                value=_address_value(address, "country"),
                max_chars=255,
            )

        notes = st.text_area(
            "Notes",
            value=client["notes"] if client else "",
            max_chars=5000,
        )

        submitted = st.form_submit_button(
            "Create client" if creating else "Save client changes",
            type="primary",
        )

    if not submitted:
        return

    address_values = {
        "address_line_1": address_line_1,
        "address_line_2": address_line_2,
        "suburb": suburb,
        "state": state,
        "postcode": postcode,
        "country": address_country,
    }

    billing_address = {
        key: value.strip()
        for key, value in address_values.items()
        if value and value.strip()
    }

    values = {
        "client_type": client_type,
        "legal_name": legal_name,
        "country_code": country_code,
        "trading_name": trading_name or None,
        "business_identifier": business_identifier or None,
        "identifier_type": identifier_type or None,
        "email": email or None,
        "phone": phone or None,
        "website": website or None,
        "billing_address": billing_address or None,
        "notes": notes or None,
    }

    if creating:
        _run_operation(
            "Client created.",
            lambda session: create_client(
                session=session,
                actor_user_id=actor_user_id,
                **values,
            ),
        )
    else:
        _run_operation(
            "Client updated.",
            lambda session: update_client(
                session=session,
                actor_user_id=actor_user_id,
                client_id=client["id"],
                **values,
            ),
        )


def _show_contacts(actor_user_id, client, permissions):
    if client["client_type"] != "organisation":
        st.info(
            "Individual clients hold their own contact details. "
            "Separate contacts are only available for organisations."
        )
        return

    st.subheader("Organisation contacts")

    try:
        contacts = _load_contacts(actor_user_id, client["id"])
    except Exception:
        st.error("Contacts could not be loaded.")
        return

    if contacts:
        st.dataframe(
            [
                {
                    "Primary": "Yes" if contact["is_primary"] else "",
                    "Name": f"{contact['first_name']} {contact['last_name']}",
                    "Job title": contact["job_title"],
                    "Email": contact["email"],
                    "Phone": contact["phone"],
                }
                for contact in contacts
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No contacts have been added to this organisation.")

    if permissions["contacts.create"]:
        with st.expander("Add contact"):
            with st.form(f"create_contact_{client['id']}"):
                first_name = st.text_input("First name *", max_chars=100)
                last_name = st.text_input("Last name *", max_chars=100)
                job_title = st.text_input("Job title", max_chars=150)
                email = st.text_input("Email", max_chars=254)
                phone = st.text_input("Phone", max_chars=50)
                is_primary = st.checkbox("Set as primary contact")
                notes = st.text_area("Notes", max_chars=5000)

                submitted = st.form_submit_button(
                    "Add contact",
                    type="primary",
                )

            if submitted:
                _run_operation(
                    "Contact created.",
                    lambda session: create_contact(
                        session=session,
                        actor_user_id=actor_user_id,
                        client_id=client["id"],
                        first_name=first_name,
                        last_name=last_name,
                        job_title=job_title or None,
                        email=email or None,
                        phone=phone or None,
                        is_primary=is_primary,
                        notes=notes or None,
                    ),
                )

    if not contacts:
        return

    contact_options = {
        contact["id"]: (
            f'{contact["first_name"]} {contact["last_name"]}'
            + (" (Primary)" if contact["is_primary"] else "")
        )
        for contact in contacts
    }

    selected_contact_id = st.selectbox(
        "Select a contact to manage",
        options=list(contact_options),
        format_func=lambda value: contact_options[value],
        key=f"selected_contact_{client['id']}",
    )

    selected_contact = next(
        contact for contact in contacts
        if contact["id"] == selected_contact_id
    )

    if permissions["contacts.edit"]:
        with st.expander("Edit selected contact"):
            with st.form(f"edit_contact_{selected_contact_id}"):
                first_name = st.text_input(
                    "First name *",
                    value=selected_contact["first_name"],
                    max_chars=100,
                )
                last_name = st.text_input(
                    "Last name *",
                    value=selected_contact["last_name"],
                    max_chars=100,
                )
                job_title = st.text_input(
                    "Job title",
                    value=selected_contact["job_title"],
                    max_chars=150,
                )
                email = st.text_input(
                    "Email",
                    value=selected_contact["email"],
                    max_chars=254,
                )
                phone = st.text_input(
                    "Phone",
                    value=selected_contact["phone"],
                    max_chars=50,
                )
                is_primary = st.checkbox(
                    "Primary contact",
                    value=selected_contact["is_primary"],
                )
                notes = st.text_area(
                    "Notes",
                    value=selected_contact["notes"],
                    max_chars=5000,
                )

                submitted = st.form_submit_button(
                    "Save contact",
                    type="primary",
                )

            if submitted:
                _run_operation(
                    "Contact updated.",
                    lambda session: update_contact(
                        session=session,
                        actor_user_id=actor_user_id,
                        contact_id=selected_contact_id,
                        first_name=first_name,
                        last_name=last_name,
                        job_title=job_title or None,
                        email=email or None,
                        phone=phone or None,
                        is_primary=is_primary,
                        notes=notes or None,
                    ),
                )

    if permissions["contacts.delete"]:
        with st.expander("Delete selected contact"):
            st.warning(
                "This permanently deletes the selected contact record."
            )
            confirm_delete = st.checkbox(
                "I confirm that this contact should be deleted.",
                key=f"confirm_delete_contact_{selected_contact_id}",
            )

            if st.button(
                "Delete contact",
                key=f"delete_contact_{selected_contact_id}",
                type="secondary",
                disabled=not confirm_delete,
            ):
                _run_operation(
                    "Contact deleted.",
                    lambda session: delete_contact(
                        session,
                        actor_user_id,
                        selected_contact_id,
                    ),
                )


def show_clients(actor_user_id):
    """Render client and organisation contact management."""

    st.title("Clients")
    st.caption(
        "Manage client organisations, individual clients and their contacts."
    )

    try:
        permissions = _load_permissions(actor_user_id)

        if not permissions["contacts.view"]:
            st.error("You are not authorised to view clients.")
            return

        clients = _load_clients(actor_user_id)

    except Exception:
        st.error("Client records could not be loaded.")
        return

    st.subheader("Client directory")

    col1, col2 = st.columns(2)

    with col1:
        type_filter = st.selectbox(
            "Client type",
            ["All", "Organisation", "Individual"],
        )

    with col2:
        search = st.text_input(
            "Search clients",
            placeholder="Search by client name, email or country",
        ).strip().casefold()

    filtered_clients = clients

    if type_filter == "Organisation":
        filtered_clients = [
            client for client in filtered_clients
            if client["client_type"] == "organisation"
        ]
    elif type_filter == "Individual":
        filtered_clients = [
            client for client in filtered_clients
            if client["client_type"] == "individual"
        ]

    if search:
        filtered_clients = [
            client for client in filtered_clients
            if search in " ".join(
                str(value)
                for value in client.values()
                if value is not None
            ).casefold()
        ]

    st.caption(
        f"Showing {len(filtered_clients)} of {len(clients)} clients."
    )

    if filtered_clients:
        st.dataframe(
            [
                {
                    "Type": client["client_type"].title(),
                    "Client": client["legal_name"],
                    "Trading name": client["trading_name"],
                    "Country": client["country_code"],
                    "Email": client["email"],
                    "Phone": client["phone"],
                }
                for client in filtered_clients
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("No clients match the current filters.")

    if permissions["contacts.create"]:
        with st.expander("Create a new client"):
            _client_form(
                actor_user_id,
                can_create=True,
            )

    if not clients:
        st.info("There are no client records yet.")
        return

    client_options = {
        client["id"]: (
            f'{client["legal_name"]} ({client["country_code"]})'
        )
        for client in clients
    }

    selected_client_id = st.selectbox(
        "Select a client to manage",
        options=list(client_options),
        format_func=lambda value: client_options[value],
        key="selected_client_record",
    )

    selected_client = next(
        client for client in clients
        if client["id"] == selected_client_id
    )

    with get_session() as session:
        from src.security.client_service import get_client

        record = get_client(
            session,
            actor_user_id,
            selected_client_id,
        )

        client_details = {
            "id": record.id,
            "client_type": record.client_type,
            "legal_name": record.legal_name,
            "trading_name": record.trading_name or "",
            "country_code": record.country_code,
            "business_identifier": record.business_identifier or "",
            "identifier_type": record.identifier_type or "",
            "email": record.email or "",
            "phone": record.phone or "",
            "website": record.website or "",
            "billing_address": record.billing_address or {},
            "notes": record.notes or "",
        }

    st.divider()
    st.subheader(selected_client["legal_name"])

    if selected_client["trading_name"]:
        st.write(f'Trading as: {selected_client["trading_name"]}')

    if permissions["contacts.edit"]:
        with st.expander("Edit client details"):
            _client_form(
                actor_user_id,
                client=client_details,
                can_edit=True,
            )

    _show_contacts(
        actor_user_id,
        selected_client,
        permissions,
    )

    if permissions["contacts.delete"]:
        st.divider()
        with st.expander("Delete client"):
            st.warning(
                "A client can only be deleted when it has no attached contacts."
            )
            confirm_delete = st.checkbox(
                "I confirm that this client should be deleted.",
                key=f"confirm_delete_client_{selected_client_id}",
            )

            if st.button(
                "Delete client",
                key=f"delete_client_{selected_client_id}",
                disabled=not confirm_delete,
            ):
                _run_operation(
                    "Client deleted.",
                    lambda session: delete_client(
                        session,
                        actor_user_id,
                        selected_client_id,
                    ),
                )
