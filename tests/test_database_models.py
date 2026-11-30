from src.database.models import Base


def test_required_security_tables_exist():
    expected = {
        "users",
        "roles",
        "permissions",
        "user_roles",
        "role_permissions",
        "user_permissions",
        "user_sessions",
        "audit_events",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))


def test_user_has_password_hash_not_plain_password():
    columns = set(Base.metadata.tables["users"].columns.keys())
    assert "password_hash" in columns
    assert "password" not in columns


def test_user_permissions_support_individual_overrides():
    columns = set(Base.metadata.tables["user_permissions"].columns.keys())
    assert {
        "user_id",
        "permission_id",
        "allowed",
        "reason",
        "granted_by_user_id",
        "expires_at",
        "updated_at",
    }.issubset(columns)


def test_role_assignments_record_grantor_and_expiry():
    columns = set(Base.metadata.tables["user_roles"].columns.keys())
    assert {
        "user_id",
        "role_id",
        "assigned_at",
        "assigned_by_user_id",
        "expires_at",
    }.issubset(columns)


def test_role_permissions_record_grantor():
    columns = set(Base.metadata.tables["role_permissions"].columns.keys())
    assert {
        "role_id",
        "permission_id",
        "granted_at",
        "granted_by_user_id",
    }.issubset(columns)


def test_sessions_support_revocation():
    columns = set(Base.metadata.tables["user_sessions"].columns.keys())
    assert {"token_hash", "expires_at", "revoked_at"}.issubset(columns)


def test_audit_events_record_actor_and_timestamp():
    columns = set(Base.metadata.tables["audit_events"].columns.keys())
    assert {
        "actor_user_id",
        "event_type",
        "entity_type",
        "details",
        "occurred_at",
    }.issubset(columns)


def test_all_foreign_keys_resolve():
    for table in Base.metadata.tables.values():
        for column in table.columns:
            for foreign_key in column.foreign_keys:
                assert foreign_key.column is not None
