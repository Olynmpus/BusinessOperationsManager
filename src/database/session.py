from contextlib import contextmanager

from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from config.settings import DATABASE_PATH
from src.database.connection import get_engine, verify_database_connection
from src.database.models import Base

SessionLocal = sessionmaker(
    bind=get_engine(),
    autoflush=False,
    expire_on_commit=False,
)

@contextmanager
def get_session():
    """Provide a database session without automatically committing."""
    session = SessionLocal()

    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

def initialise_database():
    """
    Create the schema only when the database file does not exist.

    Existing databases are verified, never silently recreated.
    Alembic migration metadata is permitted alongside application tables.
    """
    database_already_existed = DATABASE_PATH.exists()
    engine = get_engine()

    with engine.connect() as connection:
        inspector = inspect(connection)
        existing_tables = set(inspector.get_table_names())

        # Alembic owns this table. It is migration metadata, not an
        # application table represented in SQLAlchemy Base metadata.
        if "alembic_version" in existing_tables:
            alembic_columns = {
                column["name"]
                for column in inspector.get_columns("alembic_version")
            }

            if alembic_columns != {"version_num"}:
                raise RuntimeError(
                    "The Alembic migration metadata table has an "
                    "unexpected structure. Database was not modified."
                )

    expected_tables = set(Base.metadata.tables.keys())

    if not database_already_existed:
        if existing_tables:
            raise RuntimeError(
                "Unexpected tables found in a database marked as new."
            )

        Base.metadata.create_all(engine)

    else:
        if not existing_tables:
            raise RuntimeError(
                "An existing database contains no tables. "
                "Database was not modified."
            )

        application_tables = existing_tables - {"alembic_version"}

        if application_tables != expected_tables:
            missing = sorted(expected_tables - application_tables)
            unexpected = sorted(application_tables - expected_tables)

            raise RuntimeError(
                "Database schema does not match the application models. "
                f"Missing tables: {missing}. "
                f"Unexpected tables: {unexpected}. "
                "Database was not modified."
            )

    result = verify_database_connection()

    if not result["cipher_version"]:
        raise RuntimeError("SQLCipher encryption is not available.")

    if not result["foreign_keys_enabled"]:
        raise RuntimeError("Database foreign-key enforcement is disabled.")

    if result["integrity"] != "ok":
        raise RuntimeError(
            f"Database integrity check failed: {result['integrity']}"
        )

    return result
