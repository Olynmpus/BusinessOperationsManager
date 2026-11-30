import pytest

from src.security.key_manager import derive_key


def test_database_and_document_keys_are_different():
    database_key = derive_key("database")
    document_key = derive_key("documents")

    assert len(database_key) == 32
    assert len(document_key) == 32
    assert database_key != document_key


def test_key_derivation_is_repeatable():
    first = derive_key("database")
    second = derive_key("database")

    assert first == second


def test_unsupported_key_purpose_is_rejected():
    with pytest.raises(ValueError):
        derive_key("unsupported")
