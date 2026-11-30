import streamlit as st

from src.database.session import get_session
from src.security.business_service import (
    create_business,
    get_business,
    update_business,
)
from src.security.permission_service import (
    PermissionDenied,
    has_permission,
    require_permission,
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
            "The business profile operation failed. "
            "The transaction was rolled back. Check the application logs."
        )


def _load_profile(actor_user_id):
    with get_session() as session:
        require_permission(session, actor_user_id, "business.view")
        profile = get_business(session, actor_user_id)

        if profile is None:
            return None

        return {
            "legal_name": profile.legal_name or "",
            "trading_name": profile.trading_name or "",
            "abn": profile.abn or "",
            "business_email": profile.business_email or "",
            "phone": profile.phone or "",
            "website": profile.website or "",
            "business_address": profile.business_address or {},
        }


def _address_value(address, key):
    return address.get(key, "") if isinstance(address, dict) else ""


def _show_profile_form(actor_user_id, profile, can_create, can_edit):
    creating = profile is None

    if creating and not can_create:
        st.info(
            "A business profile has not yet been created. "
            "You do not have permission to create one."
        )
        return

    if not creating and not can_edit:
        st.info("You have read-only access to this business profile.")
        return

    address = profile["business_address"] if profile else {}

    st.subheader(
        "Create business profile" if creating else "Edit business profile"
    )

    st.caption(
        "Sole trader profile. This is the shared business identity "
        "for the application."
    )

    with st.form("business_profile_form"):
        legal_name = st.text_input(
            "Legal name *",
            value=profile["legal_name"] if profile else "",
            max_chars=200,
            help="Your legal name as the sole trader.",
        )

        trading_name = st.text_input(
            "Trading name",
            value=profile["trading_name"] if profile else "",
            max_chars=200,
        )

        abn = st.text_input(
            "Australian Business Number (ABN)",
            value=profile["abn"] if profile else "",
            max_chars=14,
            help="Enter 11 digits. Spaces are accepted.",
        )

        st.divider()
        st.subheader("Contact details")

        business_email = st.text_input(
            "Business email",
            value=profile["business_email"] if profile else "",
            max_chars=254,
        )

        phone = st.text_input(
            "Phone",
            value=profile["phone"] if profile else "",
            max_chars=50,
        )

        website = st.text_input(
            "Website",
            value=profile["website"] if profile else "",
            max_chars=255,
            help="Include https:// or http://.",
        )

        st.divider()
        st.subheader("Business address")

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
                "Suburb / town",
                value=_address_value(address, "suburb"),
                max_chars=255,
            )

            state = st.text_input(
                "State / territory",
                value=_address_value(address, "state"),
                max_chars=255,
            )

        with col2:
            postcode = st.text_input(
                "Postcode",
                value=_address_value(address, "postcode"),
                max_chars=255,
            )

            country = st.text_input(
                "Country",
                value=_address_value(address, "country") or "Australia",
                max_chars=255,
            )

        submitted = st.form_submit_button(
            "Create business profile" if creating else "Save changes",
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
        "country": country,
    }

    business_address = {
        key: value.strip()
        for key, value in address_values.items()
        if value and value.strip()
    }

    values = {
        "legal_name": legal_name,
        "trading_name": trading_name or None,
        "abn": abn or None,
        "business_email": business_email or None,
        "phone": phone or None,
        "website": website or None,
        "business_address": business_address or None,
    }

    if creating:
        _run_operation(
            "Business profile created.",
            lambda session: create_business(
                session=session,
                actor_user_id=actor_user_id,
                **values,
            ),
        )
    else:
        _run_operation(
            "Business profile updated.",
            lambda session: update_business(
                session=session,
                actor_user_id=actor_user_id,
                **values,
            ),
        )


def show_business_profile(actor_user_id):
    """Render the shared sole-trader business profile."""

    try:
        with get_session() as session:
            can_view = has_permission(
                session, actor_user_id, "business.view"
            )
            can_create = has_permission(
                session, actor_user_id, "business.create"
            )
            can_edit = has_permission(
                session, actor_user_id, "business.edit"
            )

        if not can_view:
            st.error(
                "You are not authorised to view the business profile."
            )
            return

        profile = _load_profile(actor_user_id)

    except PermissionDenied:
        st.error(
            "You are not authorised to view the business profile."
        )
        return
    except Exception:
        st.error(
            "The business profile could not be loaded. "
            "Check the application environment."
        )
        return

    st.title("Business profile")
    st.caption(
        "Manage the shared legal and contact details for this "
        "sole-trader business."
    )

    if profile is None:
        st.info("No business profile has been created yet.")
    else:
        st.subheader(profile["legal_name"])

        if profile["trading_name"]:
            st.write(f"Trading as: {profile['trading_name']}")

        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("ABN", profile["abn"] or "Not provided")

        with col2:
            st.metric(
                "Business email",
                profile["business_email"] or "Not provided",
            )

        with col3:
            st.metric("Phone", profile["phone"] or "Not provided")

        if profile["website"]:
            st.write(f"Website: {profile['website']}")

        address = profile["business_address"]
        address_lines = [
            address.get("address_line_1"),
            address.get("address_line_2"),
            address.get("suburb"),
            address.get("state"),
            address.get("postcode"),
            address.get("country"),
        ]

        formatted_address = ", ".join(
            value for value in address_lines if value
        )

        st.write(
            f"Business address: {formatted_address or 'Not provided'}"
        )

        st.divider()

    _show_profile_form(
        actor_user_id=actor_user_id,
        profile=profile,
        can_create=can_create,
        can_edit=can_edit,
    )
