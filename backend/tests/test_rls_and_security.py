import uuid
import pytest
from cryptography.fernet import InvalidToken


def test_user_bound_encryption_prevents_cross_user_decryption():
    from app.services.crypto import encrypt, encrypt_for_user, decrypt_for_user

    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    secret = "sk-secret-api-key-123456"

    ct = encrypt_for_user(secret, user_a)
    assert ct.startswith("u1:")
    assert decrypt_for_user(ct, user_a) == secret

    with pytest.raises(InvalidToken):
        decrypt_for_user(ct, user_b)

    # Legacy global ciphertext remains readable for backward compatibility
    legacy_ct = encrypt(secret)
    assert decrypt_for_user(legacy_ct, user_a) == secret


def test_anti_postman_and_origin_guard(monkeypatch):
    from app.config import settings
    from app.services.client_guard import check_api_client_allowed

    monkeypatch.setattr(settings, "block_api_clients", True)

    # 1. Postman User-Agent is blocked
    err_pm = check_api_client_allowed(
        "/settings/llm",
        "GET",
        {
            "User-Agent": "PostmanRuntime/7.39.0",
            "Origin": "http://localhost:3000",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert err_pm is not None and "Direct API client" in err_pm

    # 2. curl User-Agent is blocked
    err_curl = check_api_client_allowed("/profile/", "GET", {"User-Agent": "curl/8.4.0"})
    assert err_curl is not None

    # 3. Spoofed Mozilla UA without valid Origin/Referer + Sec-Fetch-Site is blocked
    err_direct = check_api_client_allowed("/settings/llm", "GET", {"User-Agent": "Mozilla/5.0"})
    assert err_direct is not None

    # 4. Valid browser Origin + Sec-Fetch-Site passes guard
    assert (
        check_api_client_allowed(
            "/settings/llm",
            "GET",
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                "Origin": "http://localhost:3000",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        is None
    )

    # 5. Same-origin browser GET without Origin header (e.g. page refresh) passes guard
    assert (
        check_api_client_allowed(
            "/jobs/queue/page",
            "GET",
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                "Sec-Fetch-Site": "same-origin",
            },
        )
        is None
    )

    # 6. Chrome extension origin passes guard
    assert (
        check_api_client_allowed(
            "/settings/llm",
            "GET",
            {
                "User-Agent": "Mozilla/5.0",
                "Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop",
            },
        )
        is None
    )

    # 6. Health & OAuth callback remain exempt
    assert check_api_client_allowed("/health", "GET", {"User-Agent": "curl/8.4.0"}) is None
    assert check_api_client_allowed("/gmail/callback", "GET", {"User-Agent": "Mozilla/5.0"}) is None


def test_rls_migration_matches_schema_columns(monkeypatch):
    import ast
    import importlib.util
    import sys
    from pathlib import Path
    from types import ModuleType, SimpleNamespace

    backend_dir = Path(__file__).resolve().parents[1]
    table_columns: dict[str, set[str]] = {}
    for model_file in (backend_dir / "app" / "models").glob("*.py"):
        tree = ast.parse(model_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            tablename = None
            cols: set[str] = set()
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for tgt in stmt.targets:
                        if isinstance(tgt, ast.Name) and tgt.id == "__tablename__" and isinstance(stmt.value, ast.Constant):
                            tablename = stmt.value.value
                elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    if isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name) and stmt.value.func.id == "mapped_column":
                        cols.add(stmt.target.id)
            if tablename:
                table_columns[tablename] = cols

    executed: list[str] = []
    op_stub = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
        execute=lambda sql: executed.append(str(sql)),
    )
    alembic_stub = ModuleType("alembic")
    alembic_stub.op = op_stub
    monkeypatch.setitem(sys.modules, "alembic", alembic_stub)

    mig_path = backend_dir / "alembic" / "versions" / "o5c6d7e8f9a0_enable_rls_user_tables.py"
    spec = importlib.util.spec_from_file_location("rls_migration", mig_path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)

    for table in mig._DIRECT_USER_TABLES:
        assert table in table_columns
        assert "user_id" in table_columns[table]

    for table in mig._PROFILE_SCOPED_TABLES:
        assert table in table_columns
        assert "profile_id" in table_columns[table]
        assert "user_id" not in table_columns[table]

    mig.upgrade()
    joined = "\n".join(executed)
    for table in mig._PROFILE_SCOPED_TABLES:
        policy_sql = next(s for s in executed if f"CREATE POLICY {table}_user_isolation" in s)
        assert f"p.id = {table}.profile_id" in policy_sql
        assert "OR user_id =" not in policy_sql
    for table in mig._DIRECT_USER_TABLES:
        policy_sql = next(s for s in executed if f"CREATE POLICY {table}_user_isolation" in s)
        assert "OR user_id =" in policy_sql
    assert "ENABLE ROW LEVEL SECURITY" in joined

    executed.clear()
    mig.downgrade()
    total_tables = len(mig._DIRECT_USER_TABLES) + len(mig._PROFILE_SCOPED_TABLES)
    assert len(executed) == 3 * total_tables
