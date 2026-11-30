from logging.config import fileConfig

from alembic import context

from src.database.connection import get_engine
from src.database.models import Base


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    raise RuntimeError(
        "Offline migrations are disabled. "
        "Migrations must use the application's encrypted SQLCipher connection."
    )


def run_migrations_online() -> None:
    # Allow tests to supply an isolated connection.
    connection = config.attributes.get("connection")

    if connection is not None:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()

        return

    # Production and normal migration commands use the application's
    # existing SQLCipher engine and Windows Credential Manager key.
    engine = get_engine()

    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
