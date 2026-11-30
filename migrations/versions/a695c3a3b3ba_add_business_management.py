"""Add sole-trader business profile.

Revision ID: a695c3a3b3ba
Revises: 6c65f449e4fc
"""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a695c3a3b3ba"
down_revision: Union[str, Sequence[str], None] = "6c65f449e4fc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_PERMISSION = "business.create"
ADMIN_ROLE_NAME = "Administrator"


def _seed_business_permission() -> None:
    connection = op.get_bind()

    roles = sa.Table("roles", sa.MetaData(), autoload_with=connection)
    permissions = sa.Table(
        "permissions", sa.MetaData(), autoload_with=connection
    )
    role_permissions = sa.Table(
        "role_permissions", sa.MetaData(), autoload_with=connection
    )

    administrator = connection.execute(
        sa.select(roles.c.id, roles.c.is_system_role).where(
            roles.c.name == ADMIN_ROLE_NAME
        )
    ).mappings().one_or_none()

    if administrator is None or not administrator["is_system_role"]:
        raise RuntimeError(
            "Cannot seed business permission: the system "
            "Administrator role was not found."
        )

    existing_permission = connection.execute(
        sa.select(permissions.c.id).where(
            permissions.c.code == NEW_PERMISSION
        )
    ).first()

    if existing_permission is not None:
        raise RuntimeError(
            "Cannot create business permission: "
            f"{NEW_PERMISSION} already exists. "
            "Resolve the existing permission before applying this migration."
        )

    permission_id = str(uuid.uuid4())

    connection.execute(
        sa.insert(permissions).values(
            id=permission_id,
            code=NEW_PERMISSION,
            module="business",
            action="create",
            description="Business Create",
        )
    )

    connection.execute(
        sa.insert(role_permissions).values(
            role_id=administrator["id"],
            permission_id=permission_id,
            granted_at=datetime.now(timezone.utc),
            granted_by_user_id=None,
        )
    )


def upgrade() -> None:
    op.create_table(
        "businesses",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=False),
        sa.Column("trading_name", sa.String(length=200), nullable=True),
        sa.Column("abn", sa.String(length=11), nullable=True),
        sa.Column("business_email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=50), nullable=True),
        sa.Column("website", sa.String(length=255), nullable=True),
        sa.Column("business_address", sa.JSON(), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    _seed_business_permission()


def downgrade() -> None:
    connection = op.get_bind()

    permissions = sa.Table(
        "permissions", sa.MetaData(), autoload_with=connection
    )
    role_permissions = sa.Table(
        "role_permissions", sa.MetaData(), autoload_with=connection
    )
    user_permissions = sa.Table(
        "user_permissions", sa.MetaData(), autoload_with=connection
    )

    permission_ids = sa.select(permissions.c.id).where(
        permissions.c.code == NEW_PERMISSION
    )

    connection.execute(
        sa.delete(role_permissions).where(
            role_permissions.c.permission_id.in_(permission_ids)
        )
    )
    connection.execute(
        sa.delete(user_permissions).where(
            user_permissions.c.permission_id.in_(permission_ids)
        )
    )
    connection.execute(
        sa.delete(permissions).where(
            permissions.c.code == NEW_PERMISSION
        )
    )

    op.drop_table("businesses")
