from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from src.database.models import Permission, Role, RolePermission


INITIAL_REVISION = "6c65f449e4fc"
BUSINESS_REVISION = "a695c3a3b3ba"
CLIENT_REVISION = "c8f1d2a6b903"
ENGAGEMENT_REVISION = "d4e7b9c21f60"

NEW_PERMISSIONS = {
    "engagements.view",
    "engagements.create",
    "engagements.edit",
    "engagements.delete",
}


def _migration_config(connection):
    project_root = Path(__file__).resolve().parents[1]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(project_root / "migrations"),
    )
    config.attributes["connection"] = connection
    return config


def test_engagement_migration_upgrade_and_downgrade(tmp_path):
    database_path = tmp_path / "engagement_migration_test.db"
    engine = create_engine(f"sqlite:///{database_path}")

    try:
        with engine.connect() as connection:
            config = _migration_config(connection)

            command.upgrade(config, INITIAL_REVISION)

            administrator_id = str(uuid.uuid4())

            connection.execute(
                text(
                    """
                    INSERT INTO roles (
                        id, name, description, is_system_role
                    )
                    VALUES (
                        :id, 'Administrator',
                        'Test administrator', 1
                    )
                    """
                ),
                {"id": administrator_id},
            )
            connection.commit()

            command.upgrade(config, "head")

            inspector = inspect(connection)
            tables = set(inspector.get_table_names())

            assert {
                "businesses",
                "clients",
                "contacts",
                "engagements",
                "engagement_fund_transactions",
                "participant_payments",
            }.issubset(tables)

            expected_columns = {
                "engagements": {
                    "id", "client_id", "reference", "name",
                    "description", "start_date", "end_date",
                    "agreed_budget", "budget_currency", "status",
                    "notes", "created_by_user_id", "created_at",
                    "updated_at",
                },
                "engagement_fund_transactions": {
                    "id", "engagement_id", "transaction_type",
                    "amount_minor_units", "currency",
                    "transaction_date", "payment_reference",
                    "evidence_reference", "notes",
                    "created_by_user_id", "created_at",
                },
                "participant_payments": {
                    "id", "engagement_id", "participant_reference",
                    "payment_source", "amount_minor_units", "currency",
                    "status", "authorised_at", "paid_at",
                    "payment_reference", "evidence_reference",
                    "notes", "created_by_user_id", "created_at",
                    "updated_at",
                },
            }

            for table_name, expected in expected_columns.items():
                actual = {
                    column["name"]
                    for column in inspector.get_columns(table_name)
                }
                assert actual == expected

            foreign_keys = inspector.get_foreign_keys("engagements")
            assert any(
                fk["constrained_columns"] == ["client_id"]
                and fk["referred_table"] == "clients"
                and fk["options"].get("ondelete") == "RESTRICT"
                for fk in foreign_keys
            )

            for table_name in (
                "engagement_fund_transactions",
                "participant_payments",
            ):
                foreign_keys = inspector.get_foreign_keys(table_name)
                assert any(
                    fk["constrained_columns"] == ["engagement_id"]
                    and fk["referred_table"] == "engagements"
                    and fk["options"].get("ondelete") == "RESTRICT"
                    for fk in foreign_keys
                )

            expected_indexes = {
                "engagements": "ix_engagements_client_id",
                "engagement_fund_transactions":
                    "ix_engagement_fund_transactions_engagement_id",
                "participant_payments":
                    "ix_participant_payments_engagement_id",
            }

            for table_name, index_name in expected_indexes.items():
                indexes = inspector.get_indexes(table_name)
                assert any(
                    index["name"] == index_name
                    for index in indexes
                )

            permissions = connection.execute(
                select(Permission.id, Permission.code).where(
                    Permission.code.in_(NEW_PERMISSIONS)
                )
            ).mappings().all()

            assert {permission["code"] for permission in permissions} == (
                NEW_PERMISSIONS
            )

            grants = connection.execute(
                select(RolePermission.permission_id).where(
                    RolePermission.role_id == administrator_id,
                    RolePermission.permission_id.in_(
                        [permission["id"] for permission in permissions]
                    ),
                )
            ).scalars().all()

            assert len(grants) == len(NEW_PERMISSIONS)

            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == ENGAGEMENT_REVISION

            assert connection.scalar(
                select(Permission.id).where(
                    Permission.code == "business.create"
                )
            ) is not None

            command.downgrade(config, CLIENT_REVISION)

            inspector = inspect(connection)
            tables = set(inspector.get_table_names())

            assert "engagements" not in tables
            assert "engagement_fund_transactions" not in tables
            assert "participant_payments" not in tables

            assert {
                "businesses",
                "clients",
                "contacts",
            }.issubset(tables)

            remaining_permissions = connection.execute(
                select(Permission.code).where(
                    Permission.code.in_(NEW_PERMISSIONS)
                )
            ).scalars().all()

            assert remaining_permissions == []

            assert connection.scalar(
                select(Permission.id).where(
                    Permission.code == "business.create"
                )
            ) is not None

            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == CLIENT_REVISION

    finally:
        engine.dispose()

