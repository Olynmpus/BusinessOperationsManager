import pytest

from src.security.auth_service import (
    hash_password,
    verify_password,
    password_needs_rehash,
)


def test_password_is_stored_as_hash():
    password = "Test-Password-2026!"

    encoded_hash = hash_password(password)

    assert encoded_hash != password
    assert encoded_hash.startswith("$argon2id$")


def test_correct_password_is_verified():
    encoded_hash = hash_password("Test-Password-2026!")

    assert verify_password("Test-Password-2026!", encoded_hash) is True


def test_incorrect_password_is_rejected():
    encoded_hash = hash_password("Test-Password-2026!")

    assert verify_password("Wrong-Password!", encoded_hash) is False


def test_invalid_hash_is_rejected():
    assert verify_password("Some-Password!", "not-a-valid-hash") is False


@pytest.mark.parametrize("password", ["", None, 123])
def test_invalid_password_cannot_be_hashed(password):
    with pytest.raises(ValueError):
        hash_password(password)


def test_empty_password_cannot_be_verified():
    encoded_hash = hash_password("Test-Password-2026!")

    assert verify_password("", encoded_hash) is False


def test_password_hash_uses_current_parameters():
    encoded_hash = hash_password("Test-Password-2026!")

    assert password_needs_rehash(encoded_hash) is False
