"""Tests for production-readiness guards: secrets validation, CORS, password rules, security headers."""
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.config import Settings
from app.api.routes.auth import RegisterRequest
from app.main import app


def test_validate_production_secrets_rejects_placeholders_when_not_debug():
    s = Settings(
        debug=False,
        secret_key="change-me-in-production-use-openssl-rand-hex-32",
        encryption_key="a-very-long-real-encryption-key-that-is-safe-1234",
    )
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        s.validate_production_secrets()

    s2 = Settings(
        debug=False,
        secret_key="a-very-long-real-secret-key-that-is-safe-1234",
        encryption_key="dev-encryption-key-32-bytes-base64=",
    )
    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        s2.validate_production_secrets()


def test_validate_production_secrets_allows_strong_keys_or_debug():
    s_prod = Settings(
        debug=False,
        secret_key="prod-secret-key-with-plenty-of-entropy-123456",
        encryption_key="prod-encryption-key-with-plenty-of-entropy-12",
    )
    s_prod.validate_production_secrets()

    s_dev = Settings(debug=True)
    s_dev.validate_production_secrets()


def test_get_cors_origins_parses_comma_list_and_drops_extension_wildcard():
    # Starlette matches allow_origins exactly, so the wildcard never worked there;
    # extension origins are matched by get_cors_origin_regex() instead.
    s = Settings(cors_origins="https://app.jobbuddy.io, https://staging.jobbuddy.io, chrome-extension://*")
    assert s.get_cors_origins() == [
        "https://app.jobbuddy.io",
        "https://staging.jobbuddy.io",
    ]


def test_cors_origin_regex_matches_extension_ids():
    import re

    any_ext = re.compile(Settings().get_cors_origin_regex())
    assert any_ext.match("chrome-extension://" + "a" * 32)
    assert not any_ext.match("https://evil.example")

    pinned = re.compile(Settings(cors_extension_ids="b" * 32).get_cors_origin_regex())
    assert pinned.match("chrome-extension://" + "b" * 32)
    assert not pinned.match("chrome-extension://" + "a" * 32)


def test_validate_production_secrets_rejects_env_example_placeholder():
    s = Settings(
        debug=False,
        secret_key="replace-with-openssl-rand-hex-32",
        encryption_key="prod-encryption-key-with-plenty-of-entropy-12",
    )
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        s.validate_production_secrets()


def test_register_request_requires_min_password_length():
    with pytest.raises(ValidationError):
        RegisterRequest(email="alice@example.com", password="short")
    req = RegisterRequest(email="alice@example.com", password="strongpassword123")
    assert req.password == "strongpassword123"


def test_security_headers_are_set_on_responses():
    client = TestClient(app)
    res = client.get("/health")
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
