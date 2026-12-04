"""
Mask secrets in log lines.

WHY
httpx logs every request at INFO as "HTTP Request: GET <full url>". SerpAPI,
YouTube and other APIs take the key as a query parameter (?api_key=…), so the
user's key was printed in plain text in the worker logs (and from there into
Render's log viewer and anything a user copies out of it).

The filter rewrites the message of matching records; it never drops a record.
"""
from __future__ import annotations

import logging
import re

_SECRET_PARAM_RE = re.compile(
    r"(?i)([?&](?:api_key|apikey|key|token|access_token|auth|secret|li_at|password)=)[^&\s\"']+"
)


def redact(text: str) -> str:
    return _SECRET_PARAM_RE.sub(r"\1***", text)


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg = clean
            record.args = ()
        return True


_installed = False


def install() -> None:
    """Attach the filter to the loggers that print request URLs. Safe to call twice."""
    global _installed
    if _installed:
        return
    f = SecretRedactingFilter()
    for name in ("httpx", "httpcore", "urllib3", "celery", "app"):
        logging.getLogger(name).addFilter(f)
    _installed = True
