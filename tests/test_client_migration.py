from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from src.database.models import Permission, Role


INITIAL_REVISION = "6c65f449e4fc"
BUSINESS_REVISION = "a695c3a3b3ba"
CLIENT_REVISION = "c8f1d2a6b903"


def _migration_config(connection):
    project_root = Path(__file__).resolve().parents[1]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(project_root / "migrations"),
    )
    config.attributes["connection"] = connection
    return config


def test_client_contact_migration_upgrade_and_downgrade(tmp_path):
    database_path = tmp_path / "migration_test.db"
    engine = create_engine(f"sqlite:///{database_path}")

    try:
        with engine.connect() as connection:
            config = _migration_config(connection)

            # Apply the initial security schema.
            command.upgrade(config, INITIAL_REVISION)

            # The existing business migration expects an Administrator role.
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
                {"id": str(uuid.uuid4())},
            )
            connection.commit()

            # Apply the business profile revision and the new client revision.
            command.upgrade(config, CLIENT_REVISION)

            inspector = inspect(connection)
            tables = set(inspector.get_table_names())

            assert "businesses" in tables
            assert "clients" in tables
            assert "contacts" in tables

            assert {
                "id",
                "client_type",
                "legal_name",
                "trading_name",
                "country_code",
                "business_identifier",
                "identifier_type",
                "email",
                "phone",
                "website",
                "billing_address",
                "notes",
                "created_by_user_id",
                "created_at",
                "updated_at",
            } == {
                column["name"]
                for column in inspector.get_columns("clients")
            }

            assert {
                "id",
                "client_id",
                "first_name",
                "last_name",
                "job_title",
                "email",
                "phone",
                "is_primary",
                "notes",
                "created_at",
                "updated_at",
            } == {
                column["name"]
                for column in inspector.get_columns("contacts")
            }

            contact_foreign_keys = inspector.get_foreign_keys("contacts")
            assert any(
                fk["constrained_columns"] == ["client_id"]
                and fk["referred_table"] == "clients"
                and fk["referred_columns"] == ["id"]
                and fk["options"].get("ondelete") == "RESTRICT"
                for fk in contact_foreign_keys
            )

            client_foreign_keys = inspector.get_foreign_keys("clients")
            assert any(
                fk["constrained_columns"] == ["created_by_user_id"]
                and fk["referred_table"] == "users"
                and fk["options"].get("ondelete") == "SET NULL"
                for fk in client_foreign_keys
            )

            contact_indexes = inspector.get_indexes("contacts")
            assert any(
                index["name"] == "ix_contacts_client_id"
                and index["column_names"] == ["client_id"]
                for index in contact_indexes
            )

            revision = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            assert revision == CLIENT_REVISION

            # The previous business migration and its permission remain intact.
            assert connection.scalar(
                select(Permission.id).where(
                    Permission.code == "business.create"
                )
            ) is not None

            # Roll back only the client/contact revision.
            command.downgrade(config, BUSINESS_REVISION)

            inspector = inspect(connection)
            tables = set(inspector.get_table_names())

            assert "clients" not in tables
            assert "contacts" not in tables
            assert "businesses" in tables

            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == BUSINESS_REVISION

            assert connection.scalar(
                select(Permission.id).where(
                    Permission.code == "business.create"
                )
            ) is not None

    finally:
        engine.dispose()

