"""Add engagements, funding transactions and participant payments.

Revision ID: d4e7b9c21f60
Revises: c8f1d2a6b903
"""

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e7b9c21f60"
down_revision: Union[str, Sequence[str], None] = "c8f1d2a6b903"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_PERMISSIONS = {
    "engagements.view": ("engagements", "view"),
    "engagements.create": ("engagements", "create"),
    "engagements.edit": ("engagements", "edit"),
    "engagements.delete": ("engagements", "delete"),
}

ADMIN_ROLE_NAME = "Administrator"


def _seed_engagement_permissions() -> None:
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
            "Cannot seed engagement permissions: the system "
            "Administrator role was not found."
        )

    existing = connection.execute(
        sa.select(permissions.c.code).where(
            permissions.c.code.in_(list(NEW_PERMISSIONS))
        )
    ).scalars().all()

    if existing:
        raise RuntimeError(
            "Cannot create engagement permissions because these "
            f"already exist: {', '.join(existing)}"
        )

    for code, (module, action) in NEW_PERMISSIONS.items():
        permission_id = str(uuid.uuid4())

        connection.execute(
            sa.insert(permissions).values(
                id=permission_id,
                code=code,
                module=module,
                action=action,
                description=code.replace(".", " ").title(),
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
        "engagements",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("reference", sa.String(50), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(5000), nullable=True),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("agreed_budget", sa.Integer(), nullable=True),
        sa.Column("budget_currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("notes", sa.String(5000), nullable=True),
        sa.Column("created_by_user_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"], ["clients.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
    )
    op.create_index(
        "ix_engagements_client_id", "engagements", ["client_id"]
    )

    op.create_table(
        "engagement_fund_transactions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("engagement_id", sa.String(36), nullable=False),
        sa.Column("transaction_type", sa.String(20), nullable=False),
        sa.Column("amount_minor_units", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "transaction_date", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column("payment_reference", sa.String(150), nullable=True),
        sa.Column("evidence_reference", sa.String(500), nullable=True),
        sa.Column("notes", sa.String(5000), nullable=True),
        sa.Column("created_by_user_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["engagement_id"], ["engagements.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_engagement_fund_transactions_engagement_id",
        "engagement_fund_transactions",
        ["engagement_id"],
    )

    op.create_table(
        "participant_payments",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("engagement_id", sa.String(36), nullable=False),
        sa.Column("participant_reference", sa.String(100), nullable=False),
        sa.Column("payment_source", sa.String(20), nullable=False),
        sa.Column("amount_minor_units", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("authorised_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_reference", sa.String(150), nullable=True),
        sa.Column("evidence_reference", sa.String(500), nullable=True),
        sa.Column("notes", sa.String(5000), nullable=True),
        sa.Column("created_by_user_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["engagement_id"], ["engagements.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_participant_payments_engagement_id",
        "participant_payments",
        ["engagement_id"],
    )

    _seed_engagement_permissions()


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
        permissions.c.code.in_(list(NEW_PERMISSIONS))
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
            permissions.c.code.in_(list(NEW_PERMISSIONS))
        )
    )

    op.drop_index(
        "ix_participant_payments_engagement_id",
        table_name="participant_payments",
    )
    op.drop_table("participant_payments")

    op.drop_index(
        "ix_engagement_fund_transactions_engagement_id",
        table_name="engagement_fund_transactions",
    )
    op.drop_table("engagement_fund_transactions")

    op.drop_index(
        "ix_engagements_client_id",
        table_name="engagements",
    )
    op.drop_table("engagements")
