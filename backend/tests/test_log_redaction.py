"""API keys in request URLs must never reach the logs."""
import logging

from app.log_redaction import SecretRedactingFilter, redact


def test_redacts_api_key_in_url():
    line = 'HTTP Request: GET https://serpapi.com/search?engine=google&q=java&api_key=abc123SECRET "HTTP/1.1 401"'
    out = redact(line)
    assert "abc123SECRET" not in out
    assert "api_key=***" in out and "q=java" in out


def test_filter_rewrites_formatted_records(caplog):
    logger = logging.getLogger("httpx.test-redaction")
    logger.addFilter(SecretRedactingFilter())
    with caplog.at_level(logging.INFO, logger="httpx.test-redaction"):
        logger.info("HTTP Request: %s %s", "GET", "https://x.test/a?key=SECRET1&token=SECRET2&page=2")
    text = caplog.text
    assert "SECRET1" not in text and "SECRET2" not in text
    assert "page=2" in text
