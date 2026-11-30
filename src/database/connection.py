from functools import lru_cache

from sqlcipher3 import dbapi2 as sqlcipher
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from config.settings import DATABASE_PATH, ensure_data_directories
from src.security.key_manager import get_database_key_hex


def _create_encrypted_connection():
    ensure_data_directories()

    key_hex = get_database_key_hex()

    connection = sqlcipher.connect(
        str(DATABASE_PATH),
        timeout=30,
    )

    try:
        cursor = connection.cursor()

        # Apply the encryption key before accessing database contents.
        cursor.execute(f"""PRAGMA key = "x'{key_hex}'" """)

        cursor.execute("PRAGMA cipher_memory_security = ON")
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA busy_timeout = 30000")

        # Validate that the database can be opened with this key.
        cursor.execute("SELECT count(*) FROM sqlite_master").fetchone()

        return connection

    except Exception:
        connection.close()
        raise


@lru_cache(maxsize=1)
def get_engine():
    return create_engine(
        "sqlite+pysqlite://",
        creator=_create_encrypted_connection,
        poolclass=NullPool,
        future=True,
    )


def verify_database_connection():
    engine = get_engine()

    with engine.connect() as connection:
        cipher_version = connection.execute(
            text("PRAGMA cipher_version")
        ).scalar_one()

        foreign_keys = connection.execute(
            text("PRAGMA foreign_keys")
        ).scalar_one()

        database_integrity = connection.execute(
            text("PRAGMA integrity_check")
        ).scalar_one()

    return {
        "cipher_version": cipher_version,
        "foreign_keys_enabled": foreign_keys == 1,
        "integrity": database_integrity,
    }
