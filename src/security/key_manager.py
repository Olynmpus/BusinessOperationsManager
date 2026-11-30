import base64
import secrets

import keyring
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


SERVICE_NAME = "BusinessOperationsManager"
ACCOUNT_NAME = "master-encryption-key"


def _validate_backend():
    backend = keyring.get_keyring()
    module = type(backend).__module__
    name = type(backend).__name__

    if "Windows" not in module or "WinVault" not in name:
        raise RuntimeError(
            "Windows Credential Manager backend is required. "
            f"Current backend: {module}.{name}"
        )


def get_or_create_master_key() -> bytes:
    """Retrieve or create the 256-bit master encryption key."""

    _validate_backend()

    stored = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)

    if stored is not None:
        try:
            key = base64.b64decode(stored, validate=True)
        except Exception as exc:
            raise RuntimeError("Stored encryption key is invalid.") from exc

        if len(key) != 32:
            raise RuntimeError("Stored encryption key has invalid length.")

        return key

    key = secrets.token_bytes(32)
    encoded = base64.b64encode(key).decode("ascii")

    keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, encoded)

    # Verify that the key was persisted.
    verification = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)

    if verification != encoded:
        raise RuntimeError("Could not verify stored encryption key.")

    return key


def derive_key(purpose: str) -> bytes:
    """Derive independent encryption keys from the master key."""

    allowed = {
        "database",
        "documents",
        "backups",
    }

    if purpose not in allowed:
        raise ValueError("Unsupported encryption key purpose.")

    master_key = get_or_create_master_key()

    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=f"BusinessOperationsManager/{purpose}/v1".encode("utf-8"),
    ).derive(master_key)


def get_database_key_hex() -> str:
    """Return the database key in SQLCipher-compatible hexadecimal form."""

    return derive_key("database").hex()
