from datetime import date, datetime, time, timedelta, timezone

import streamlit as st
from sqlalchemy import select

from src.database.models import (
    Permission,
    Role,
    RolePermission,
    User,
    UserPermission,
    UserRole,
)
from src.database.session import get_session
from src.security.permission_service import (
    PermissionDenied,
    has_permission,
    require_permission,
)
from src.security.user_management_service import (
    create_user,
    force_user_password_change,
    set_user_active,
    update_user_details,
)
from src.security.role_management_service import (
    assign_role,
    create_role,
    remove_role,
    remove_user_permission,
    set_role_permission,
    set_user_permission,
    update_role,
)


def _load_reference_data():
    with get_session() as session:
        users = session.scalars(
            select(User).order_by(User.username)
        ).all()

        roles = session.scalars(
            select(Role).order_by(Role.name)
        ).all()

        permissions = session.scalars(
            select(Permission).order_by(
                Permission.module,
                Permission.action,
            )
        ).all()

        return (
            [
                {
                    "id": user.id,
                    "username": user.username,
                    "display_name": user.display_name,
                    "is_active": user.is_active,
                    "must_change_password": user.must_change_password,
                }
                for user in users
            ],
            [
                {
                    "id": role.id,
                    "name": role.name,
                    "description": role.description,
                    "is_system_role": role.is_system_role,
                }
                for role in roles
            ],
            [
                {
                    "id": permission.id,
                    "code": permission.code,
                    "module": permission.module,
                    "action": permission.action,
                    "description": permission.description,
                }
                for permission in permissions
            ],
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
            "Check the application logs for further details."
        )


def _expiry_date_input(key_prefix):
    enabled = st.checkbox(
        "Set an expiry date",
        key=f"{key_prefix}_expiry_enabled",
    )

    if not enabled:
        return None

    expiry_date = st.date_input(
        "Expiry date",
        value=date.today() + timedelta(days=30),
        min_value=date.today(),
        key=f"{key_prefix}_expiry_date",
    )

    return datetime.combine(
        expiry_date,
        time.max,
        tzinfo=timezone.utc,
    )


def _user_label(user):
    status = "Active" if user["is_active"] else "Inactive"
    return (
        f'{user["display_name"]} '
        f'({user["username"]}) — {status}'
    )


def _role_label(role):
    suffix = " — System role" if role["is_system_role"] else ""
    return f'{role["name"]}{suffix}'


def _show_users(users, actor_user_id):
    st.subheader("Create user")

    with st.form("security_create_user_form"):
        username = st.text_input(
            "Username",
            max_chars=100,
            key="security_new_username",
        )
        display_name = st.text_input(
            "Display name",
            max_chars=150,
            key="security_new_display_name",
        )
        temporary_password = st.text_input(
            "Temporary password",
            type="password",
            key="security_new_password",
            help="The user must change this password at first login.",
        )

        create_submitted = st.form_submit_button(
            "Create user",
            type="primary",
        )

    if create_submitted:
        _run_operation(
            "User account created. It has no roles or permissions.",
            lambda session: create_user(
                session=session,
                actor_user_id=actor_user_id,
                username=username,
                display_name=display_name,
                temporary_password=temporary_password,
            ),
        )

    st.divider()
    st.subheader("Manage existing users")

    if not users:
        st.info("There are no user accounts.")
        return

    selected_user = st.selectbox(
        "Select user",
        users,
        format_func=_user_label,
        key="security_manage_user",
    )

    st.caption(
        f'Account status: '
        f'{"Active" if selected_user["is_active"] else "Inactive"}'
    )

    with st.form("security_update_user_form"):
        new_username = st.text_input(
            "Username",
            value=selected_user["username"],
            max_chars=100,
        )
        new_display_name = st.text_input(
            "Display name",
            value=selected_user["display_name"],
            max_chars=150,
        )

        update_submitted = st.form_submit_button(
            "Save user details",
        )

    if update_submitted:
        _run_operation(
            "User details updated.",
            lambda session: update_user_details(
                session=session,
                actor_user_id=actor_user_id,
                target_user_id=selected_user["id"],
                username=new_username,
                display_name=new_display_name,
            ),
        )

    col1, col2 = st.columns(2)

    with col1:
        if selected_user["is_active"]:
            if st.button(
                "Deactivate account",
                key="security_deactivate_user",
                type="secondary",
            ):
                _run_operation(
                    "User account deactivated and active sessions revoked.",
                    lambda session: set_user_active(
                        session=session,
                        actor_user_id=actor_user_id,
                        target_user_id=selected_user["id"],
                        is_active=False,
                    ),
                )
        else:
            if st.button(
                "Activate account",
                key="security_activate_user",
                type="secondary",
            ):
                _run_operation(
                    "User account activated.",
                    lambda session: set_user_active(
                        session=session,
                        actor_user_id=actor_user_id,
                        target_user_id=selected_user["id"],
                        is_active=True,
                    ),
                )

    with col2:
        if st.button(
            "Force password change",
            key="security_force_password_change",
        ):
            _run_operation(
                "The user will be required to change their password.",
                lambda session: force_user_password_change(
                    session=session,
                    actor_user_id=actor_user_id,
                    target_user_id=selected_user["id"],
                ),
            )


def _show_roles(users, roles, actor_user_id):
    st.subheader("Create custom role")

    with st.form("security_create_role_form"):
        name = st.text_input(
            "Role name",
            max_chars=100,
            key="security_new_role_name",
        )
        description = st.text_input(
            "Description",
            max_chars=255,
            key="security_new_role_description",
        )

        create_submitted = st.form_submit_button(
            "Create role",
            type="primary",
        )

    if create_submitted:
        _run_operation(
            "Custom role created. No permissions have been granted.",
            lambda session: create_role(
                session=session,
                actor_user_id=actor_user_id,
                name=name,
                description=description,
            ),
        )

    st.divider()
    st.subheader("Edit custom role")

    custom_roles = [
        role for role in roles if not role["is_system_role"]
    ]

    if custom_roles:
        selected_role = st.selectbox(
            "Select custom role",
            custom_roles,
            format_func=_role_label,
            key="security_edit_role",
        )

        with st.form("security_update_role_form"):
            updated_name = st.text_input(
                "Role name",
                value=selected_role["name"],
                max_chars=100,
            )
            updated_description = st.text_input(
                "Description",
                value=selected_role["description"],
                max_chars=255,
            )

            update_submitted = st.form_submit_button(
                "Save role",
            )

        if update_submitted:
            _run_operation(
                "Role updated.",
                lambda session: update_role(
                    session=session,
                    actor_user_id=actor_user_id,
                    role_id=selected_role["id"],
                    name=updated_name,
                    description=updated_description,
                ),
            )
    else:
        st.info("No custom roles have been created.")

    st.divider()
    st.subheader("Assign role to user")

    if users and roles:
        with st.form("security_assign_role_form"):
            target_user = st.selectbox(
                "User",
                users,
                format_func=_user_label,
            )
            target_role = st.selectbox(
                "Role",
                roles,
                format_func=_role_label,
            )

            expiry = _expiry_date_input("security_role_assignment")

            assign_submitted = st.form_submit_button(
                "Assign role",
                type="primary",
            )

        if assign_submitted:
            _run_operation(
                "Role assignment saved.",
                lambda session: assign_role(
                    session=session,
                    actor_user_id=actor_user_id,
                    user_id=target_user["id"],
                    role_id=target_role["id"],
                    expires_at=expiry,
                ),
            )

    st.divider()
    st.subheader("Current role assignments")

    with get_session() as session:
        assignments = session.execute(
            select(UserRole, User, Role)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .order_by(User.username, Role.name)
        ).all()

        assignment_rows = [
            {
                "user_id": assignment.user_id,
                "role_id": assignment.role_id,
                "username": user.username,
                "role_name": role.name,
                "expires_at": assignment.expires_at,
            }
            for assignment, user, role in assignments
        ]

    if not assignment_rows:
        st.info("There are no role assignments.")
        return

    for index, assignment in enumerate(assignment_rows):
        expiry_text = (
            assignment["expires_at"].isoformat()
            if assignment["expires_at"]
            else "Never"
        )

        col1, col2 = st.columns([4, 1])

        with col1:
            st.write(
                f'**{assignment["username"]}** — '
                f'{assignment["role_name"]}'
            )
            st.caption(f"Expires: {expiry_text}")

        with col2:
            if st.button(
                "Remove",
                key=f"security_remove_assignment_{index}",
            ):
                _run_operation(
                    "Role assignment removed.",
                    lambda session, item=assignment: remove_role(
                        session=session,
                        actor_user_id=actor_user_id,
                        user_id=item["user_id"],
                        role_id=item["role_id"],
                    ),
                )


def _show_role_permissions(roles, permissions, actor_user_id):
    st.subheader("Configure role permissions")

    custom_roles = [
        role for role in roles if not role["is_system_role"]
    ]

    if not custom_roles:
        st.info("Create a custom role before configuring permissions.")
        return

    if not permissions:
        st.warning("No permissions are configured in the database.")
        return

    selected_role = st.selectbox(
        "Select custom role",
        custom_roles,
        format_func=_role_label,
        key="security_permission_role",
    )

    with get_session() as session:
        granted_ids = set(
            session.scalars(
                select(RolePermission.permission_id).where(
                    RolePermission.role_id == selected_role["id"]
                )
            ).all()
        )

    selected_ids = set()

    for permission in permissions:
        label = (
            f'{permission["code"]} '
            f'— {permission["description"]}'
        )

        if st.checkbox(
            label,
            value=permission["id"] in granted_ids,
            key=f'role_permission_{selected_role["id"]}_{permission["id"]}',
        ):
            selected_ids.add(permission["id"])

    if st.button(
        "Save role permissions",
        type="primary",
        key="security_save_role_permissions",
    ):
        changed_permissions = [
            permission
            for permission in permissions
            if (
                (permission["id"] in selected_ids)
                != (permission["id"] in granted_ids)
            )
        ]

        if not changed_permissions:
            st.info("No permission changes were made.")
            return

        def save_permissions(session):
            for permission in changed_permissions:
                set_role_permission(
                    session=session,
                    actor_user_id=actor_user_id,
                    role_id=selected_role["id"],
                    permission_code=permission["code"],
                    granted=permission["id"] in selected_ids,
                )

        _run_operation(
            "Role permissions updated.",
            save_permissions,
        )


def _show_user_overrides(users, permissions, actor_user_id):
    st.subheader("Set individual permission override")

    if not users or not permissions:
        st.info("Users and permissions must exist first.")
        return

    with st.form("security_user_override_form"):
        target_user = st.selectbox(
            "User",
            users,
            format_func=_user_label,
        )

        target_permission = st.selectbox(
            "Permission",
            permissions,
            format_func=lambda item: item["code"],
        )

        decision = st.radio(
            "Override",
            ["Allow", "Deny"],
            horizontal=True,
        )

        reason = st.text_input(
            "Reason",
            max_chars=255,
            help="A reason is required for every individual override.",
        )

        expiry = _expiry_date_input("security_user_override")

        submitted = st.form_submit_button(
            "Save override",
            type="primary",
        )

    if submitted:
        _run_operation(
            "Individual permission override saved.",
            lambda session: set_user_permission(
                session=session,
                actor_user_id=actor_user_id,
                user_id=target_user["id"],
                permission_code=target_permission["code"],
                allowed=(decision == "Allow"),
                reason=reason,
                expires_at=expiry,
            ),
        )

    st.divider()
    st.subheader("Existing individual overrides")

    with get_session() as session:
        overrides = session.execute(
            select(UserPermission, User, Permission)
            .join(User, User.id == UserPermission.user_id)
            .join(
                Permission,
                Permission.id == UserPermission.permission_id,
            )
            .order_by(User.username, Permission.code)
        ).all()

        override_rows = [
            {
                "user_id": override.user_id,
                "username": user.username,
                "permission_code": permission.code,
                "allowed": override.allowed,
                "reason": override.reason,
                "expires_at": override.expires_at,
            }
            for override, user, permission in overrides
        ]

    if not override_rows:
        st.info("There are no individual permission overrides.")
        return

    for index, override in enumerate(override_rows):
        decision_text = "Allowed" if override["allowed"] else "Denied"
        expiry_text = (
            override["expires_at"].isoformat()
            if override["expires_at"]
            else "Never"
        )

        col1, col2 = st.columns([4, 1])

        with col1:
            st.write(
                f'**{override["username"]}** — '
                f'{override["permission_code"]} — {decision_text}'
            )
            st.caption(
                f'Reason: {override["reason"] or "Not specified"}'
                f' | Expires: {expiry_text}'
            )

        with col2:
            if st.button(
                "Remove",
                key=f"security_remove_override_{index}",
            ):
                _run_operation(
                    "Individual override removed. "
                    "Role-based permission evaluation is restored.",
                    lambda session, item=override: remove_user_permission(
                        session=session,
                        actor_user_id=actor_user_id,
                        user_id=item["user_id"],
                        permission_code=item["permission_code"],
                    ),
                )


def show_security_admin(actor_user_id):
    """
    Render security administration for an authenticated administrator.

    Permission is checked before any administration data is displayed.
    Every write is delegated to the security service layer.
    """

    try:
        with get_session() as session:
            require_permission(
                session,
                actor_user_id,
                "security.manage",
            )
    except PermissionDenied:
        st.error("You are not authorised to manage application security.")
        return

    users, roles, permissions = _load_reference_data()

    st.title("Security administration")
    st.caption(
        "Manage user accounts, roles and permissions. "
        "Changes are recorded in the audit log."
    )

    user_tab, role_tab, role_permission_tab, override_tab = st.tabs(
        [
            "Users",
            "Roles",
            "Role permissions",
            "User overrides",
        ]
    )

    with user_tab:
        _show_users(users, actor_user_id)

    with role_tab:
        _show_roles(users, roles, actor_user_id)

    with role_permission_tab:
        _show_role_permissions(
            roles,
            permissions,
            actor_user_id,
        )

    with override_tab:
        _show_user_overrides(
            users,
            permissions,
            actor_user_id,
        )
