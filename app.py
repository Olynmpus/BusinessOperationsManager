import streamlit as st

from src.app_bootstrap import complete_initial_setup, initialise_application
from src.database.session import get_session
from src.security.auth_service import (
    authenticate_user,
    change_user_password,
    get_authenticated_user,
    logout_user,
)
from src.security.permission_service import has_permission
from src.security.business_service import get_business
from src.security.client_service import list_clients, list_contacts
from src.ui.business_profile import show_business_profile
from src.ui.clients import show_clients
from src.ui.engagements import show_engagements
from src.ui.security_admin import show_security_admin


st.set_page_config(
    page_title="Business Operations Manager",
    page_icon="📊",
    layout="wide",
)


def show_startup_error(error):
    st.title("Business Operations Manager")
    st.error(
        "The application could not initialise safely. "
        "The database has not been intentionally reset or recreated."
    )
    st.code(str(error))
    st.stop()


def show_first_run_setup():
    st.title("Business Operations Manager")
    st.subheader("Initial administrator setup")

    st.info(
        "This is the first application setup. Create the administrator "
        "account that will control access to the system."
    )

    with st.form("initial_administrator_form"):
        username = st.text_input(
            "Username",
            max_chars=100,
            help="At least 3 characters. Spaces are not allowed.",
        )
        display_name = st.text_input(
            "Display name",
            max_chars=150,
        )
        password = st.text_input(
            "Password",
            type="password",
            help="Use at least 12 characters.",
        )
        password_confirmation = st.text_input(
            "Confirm password",
            type="password",
        )

        submitted = st.form_submit_button(
            "Create administrator",
            type="primary",
        )

    if not submitted:
        return

    if password != password_confirmation:
        st.error("The passwords do not match.")
        return

    try:
        complete_initial_setup(
            username=username,
            display_name=display_name,
            password=password,
        )
    except (ValueError, RuntimeError) as error:
        st.error(str(error))
        return
    except Exception:
        st.error(
            "Administrator setup failed unexpectedly. "
            "The transaction was rolled back. Check the application "
            "environment before trying again."
        )
        return

    st.session_state["setup_complete_message"] = (
        "Administrator account created. You can now log in."
    )
    st.rerun()


def show_login():
    st.title("Business Operations Manager")
    st.subheader("Sign in")

    setup_message = st.session_state.pop(
        "setup_complete_message",
        None,
    )
    if setup_message:
        st.success(setup_message)

    password_changed_message = st.session_state.pop(
        "password_changed_message",
        None,
    )
    if password_changed_message:
        st.success(password_changed_message)

    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input(
            "Password",
            type="password",
        )

        submitted = st.form_submit_button(
            "Sign in",
            type="primary",
        )

    if not submitted:
        return

    try:
        with get_session() as session:
            result = authenticate_user(
                session=session,
                username=username.strip().casefold(),
                password=password,
            )
            session.commit()

        if not result.success:
            st.error(result.reason or "Login failed.")
            return

        st.session_state["auth_token"] = result.session_token
        st.rerun()

    except Exception:
        st.error(
            "Login could not be completed. Check the application "
            "environment and try again."
        )


def sign_out():
    token = st.session_state.get("auth_token")

    try:
        if token:
            with get_session() as session:
                logout_user(session, token)
                session.commit()
    finally:
        st.session_state.pop("auth_token", None)
        st.session_state.pop("show_password_change", None)

    st.rerun()


def show_password_change(user_id, forced=False):
    st.title("Change password")

    if forced:
        st.warning(
            "You must change your password before you can access "
            "the application."
        )
    else:
        st.info(
            "Enter your current password and choose a new password. "
            "You will need to sign in again after the change."
        )

    with st.form("password_change_form"):
        current_password = st.text_input(
            "Current password",
            type="password",
        )
        new_password = st.text_input(
            "New password",
            type="password",
            help="Use between 12 and 1024 characters.",
        )
        password_confirmation = st.text_input(
            "Confirm new password",
            type="password",
        )

        submitted = st.form_submit_button(
            "Update password",
            type="primary",
        )

    if submitted:
        if new_password != password_confirmation:
            st.error("The new passwords do not match.")
        else:
            try:
                with get_session() as session:
                    changed = change_user_password(
                        session=session,
                        user_id=user_id,
                        current_password=current_password,
                        new_password=new_password,
                    )
                    session.commit()

                if changed:
                    st.session_state.pop("auth_token", None)
                    st.session_state.pop("show_password_change", None)
                    st.session_state["password_changed_message"] = (
                        "Your password has been changed. "
                        "Please sign in using your new password."
                    )
                    st.rerun()
                else:
                    st.error(
                        "The current password was incorrect or the "
                        "account is no longer active."
                    )

            except ValueError as error:
                st.error(str(error))
            except Exception:
                st.error(
                    "The password could not be changed. "
                    "No successful password change was recorded."
                )

    if forced:
        if st.button("Sign out"):
            sign_out()
    else:
        if st.button("Cancel"):
            st.session_state.pop("show_password_change", None)
            st.rerun()


def show_authenticated_application(user_id, display_name):
    st.sidebar.title("Business Operations Manager")
    st.sidebar.write(f"Signed in as **{display_name}**")

    if st.sidebar.button(
        "Change password",
        use_container_width=True,
    ):
        st.session_state["show_password_change"] = True
        st.rerun()

    if st.sidebar.button(
        "Log out",
        use_container_width=True,
    ):
        sign_out()

    with get_session() as session:
        can_manage_security = has_permission(
            session,
            user_id,
            "security.manage",
        )
        can_view_business = has_permission(
            session,
            user_id,
            "business.view",
        )
        can_view_clients = has_permission(
            session,
            user_id,
            "contacts.view",
        )
        can_view_engagements = has_permission(
            session,
            user_id,
            "engagements.view",
        )

    pages = ["Dashboard"]

    if can_view_business:
        pages.append("Business profile")
    if can_view_clients:
        pages.append("Clients")
    if can_view_engagements:
        pages.append("Engagements")

    if can_manage_security:
        pages.append("Security administration")

    selected_page = st.sidebar.radio(
        "Navigation",
        pages,
        key="authenticated_navigation",
    )

    if selected_page == "Business profile":
        show_business_profile(user_id)
        return
    if selected_page == "Clients":
        show_clients(user_id)
        return
    if selected_page == "Engagements":
        show_engagements(user_id)
        return

    if selected_page == "Security administration":
        show_security_admin(user_id)
        return

    st.title("Dashboard")
    st.write(f"Welcome, {display_name}.")

    # Load only information the signed-in user is permitted to view.
    business = None
    clients = []
    contact_count = 0

    with get_session() as session:
        if can_view_business:
            business = get_business(session, user_id)

        if can_view_clients:
            clients = list_clients(session, user_id)

            for client in clients:
                if client.client_type == "organisation":
                    contact_count += len(
                        list_contacts(session, user_id, client.id)
                    )

    organisation_count = sum(
        1 for client in clients
        if client.client_type == "organisation"
    )
    individual_count = sum(
        1 for client in clients
        if client.client_type == "individual"
    )

    st.subheader("Business overview")

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        if can_view_business:
            st.metric(
                "Business profile",
                "Configured" if business else "Not set up",
            )
        else:
            st.metric("Business profile", "Restricted")

    with col2:
        st.metric(
            "Total clients",
            len(clients) if can_view_clients else "Restricted",
        )

    with col3:
        st.metric(
            "Organisations",
            organisation_count if can_view_clients else "Restricted",
        )

    with col4:
        st.metric(
            "Contacts",
            contact_count if can_view_clients else "Restricted",
        )

    st.divider()

    left_column, right_column = st.columns(2)

    with left_column:
        st.subheader("Business setup")

        if not can_view_business:
            st.info("You do not have permission to view the business profile.")
        elif business is None:
            st.warning("The business profile has not been created.")
            st.write("Use Business profile in the navigation to set it up.")
        else:
            st.write(f"**Legal name:** {business.legal_name}")
            st.write(
                f"**Trading name:** {business.trading_name or 'Not recorded'}"
            )
            st.write(
                f"**ABN:** {'Recorded' if business.abn else 'Not recorded'}"
            )

            missing_details = []

            if not business.abn:
                missing_details.append("ABN not recorded in the profile")
            if not business.business_email:
                missing_details.append("Business email")
            if not business.phone:
                missing_details.append("Business phone")
            if not business.website:
                missing_details.append("Website")
            if not business.business_address:
                missing_details.append("Business address")

            if missing_details:
                st.warning("Some business details are incomplete.")
                for item in missing_details:
                    st.write(f"- {item}")
            else:
                st.success("All listed business profile fields are populated.")

    with right_column:
        st.subheader("Client overview")

        if not can_view_clients:
            st.info("You do not have permission to view clients and contacts.")
        else:
            st.write(f"**Organisations:** {organisation_count}")
            st.write(f"**Individuals:** {individual_count}")
            st.write(f"**Total contacts:** {contact_count}")

            if not clients:
                st.info(
                    "No clients have been added yet. "
                    "Use Clients in the navigation to add your first client."
                )

    st.divider()

    st.subheader("Application status")

    status_col1, status_col2 = st.columns(2)

    with status_col1:
        st.metric("Database", "Verified")

    with status_col2:
        st.metric("Access", "Authenticated")

    st.caption("Figures are calculated from records currently stored in the application.")


def main():
    try:
        application_status = initialise_application()
    except Exception as error:
        show_startup_error(error)
        return

    database_status = application_status.database_status

    if (
        not database_status.get("cipher_version")
        or not database_status.get("foreign_keys_enabled")
        or database_status.get("integrity") != "ok"
    ):
        show_startup_error(
            RuntimeError(
                "Database security or integrity verification failed."
            )
        )
        return

    if application_status.setup_required:
        show_first_run_setup()
        return

    token = st.session_state.get("auth_token")

    if not token:
        show_login()
        return

    try:
        with get_session() as session:
            user = get_authenticated_user(
                session=session,
                raw_token=token,
            )

            if user is None:
                session.commit()
                st.session_state.pop("auth_token", None)
                st.session_state.pop("show_password_change", None)
                st.rerun()
                return

            user_id = user.id
            display_name = user.display_name
            must_change_password = user.must_change_password

            session.commit()

    except Exception:
        st.session_state.pop("auth_token", None)
        st.session_state.pop("show_password_change", None)
        st.error(
            "Your session could not be validated. Please sign in again."
        )
        st.rerun()
        return

    if must_change_password:
        show_password_change(
            user_id=user_id,
            forced=True,
        )
        return

    if st.session_state.get("show_password_change"):
        show_password_change(
            user_id=user_id,
            forced=False,
        )
        return

    show_authenticated_application(
        user_id=user_id,
        display_name=display_name,
    )


if __name__ == "__main__":
    main()
