"""
LLM client factory & multi-key quota rotation — wraps Anthropic, OpenAI, and
Google Gemini behind a common LangChain interface so the agent orchestrator
doesn't care which provider the user chose.

Supported providers (user selects in Settings and stores their own API key):
  - "anthropic" → Claude (claude-sonnet-4-6 default)
  - "openai"    → GPT-4o
  - "gemini"    → Google Gemini (free tier available via AI Studio key;
                   supports multiple API keys with automatic rotation on 429)
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Awaitable, Callable, TypeVar

# LangChain imports are deferred to avoid ImportError when the ai extras
# are not yet installed (Phase 1). They will be available from Phase 2 onward.

T = TypeVar("T")

PROVIDER_DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini-2.5-flash",  # Best available on free-tier AI Studio keys
}

# Gemini models a free AI Studio key can normally call, best first. Used to pick
# a working model when the saved one is not available on the user's plan.
GEMINI_FREE_TIER_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
]

# Shut down by Google. A saved id from this set always fails with 404, so it is
# mapped to the default instead of breaking every AI call.
RETIRED_GEMINI_MODELS = {
    "gemini-pro", "gemini-1.0-pro", "gemini-1.0-pro-latest", "gemini-pro-vision",
    "gemini-1.5-flash", "gemini-1.5-flash-latest", "gemini-1.5-flash-8b",
    "gemini-1.5-pro", "gemini-1.5-pro-latest",
}


def normalize_model_id(model: str | None) -> str:
    """'models/gemini-2.5-flash' -> 'gemini-2.5-flash'."""
    return (model or "").strip().removeprefix("models/")


def effective_model(provider: str, model_name: str | None) -> str:
    """The model id we actually call: saved id, unless empty or retired."""
    model = normalize_model_id(model_name)
    if not model or (provider == "gemini" and model in RETIRED_GEMINI_MODELS):
        return PROVIDER_DEFAULT_MODELS.get(provider, "")
    return model

# ─── Per-key quota circuit breaker ────────────────────────────────────────────
# Keyed by first 8 chars of API key (enough to distinguish keys, not expose them).
# When a 429 is hit, we record when we can retry. All subsequent calls for that
# key within the cooldown window skip it immediately and rotate to the next key.

_quota_blocked: dict[str, float] = {}  # key_prefix → unblock_timestamp

_QUOTA_ERROR_TERMS = ("429", "quota", "resource_exhausted", "rate limit", "rate_limit")


def _quota_key(api_key: str) -> str:
    if not api_key:
        return "unknown"
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def is_quota_available(api_key: str) -> bool:
    key = _quota_key(api_key)
    blocked_until = _quota_blocked.get(key, 0.0)
    return time.time() >= blocked_until


def block_quota(api_key: str, retry_seconds: int) -> None:
    key = _quota_key(api_key)
    _quota_blocked[key] = time.time() + max(retry_seconds, 10)


def shortest_cooldown_seconds(keys: list[str]) -> int:
    now = time.time()
    remaining = [
        max(0, int(_quota_blocked.get(_quota_key(k), 0.0) - now))
        for k in keys
    ]
    return min(remaining) if remaining else 60


def extract_retry_seconds(error_str: str) -> int:
    """Parse retry delay from Gemini/OpenAI 429 error messages."""
    m = (
        re.search(r"retry[_\s]*delay\s*\{?\s*seconds\s*[=:]\s*(\d+)", error_str, re.I) or
        re.search(r"please retry in\s+([\d.]+)s", error_str, re.I) or
        re.search(r"retry after\s+(\d+)", error_str, re.I) or
        re.search(r"(\d+)\s*seconds?", error_str, re.I)
    )
    return int(float(m.group(1))) if m else 60  # default 60s cooldown


# A 429 whose quota limit is 0 is not "try later": the model is simply not in
# the key's plan (e.g. gemini-2.5-pro on many free keys). Retrying or rotating
# keys cannot fix it, so it must not be treated as a temporary quota error.
_LIMIT_ZERO_RE = re.compile(r"limit[\"']?\s*[:=]\s*0\b", re.I)


def is_model_unavailable_error(text: str) -> bool:
    t = text.lower()
    if "404" in t or "not_found" in t or "is not found" in t or "not supported for generatecontent" in t:
        return "model" in t
    if ("429" in t or "resource_exhausted" in t or "quota" in t) and _LIMIT_ZERO_RE.search(text):
        return True
    return False


def is_quota_error(exc: Exception) -> bool:
    text = str(exc)
    if is_model_unavailable_error(text):
        return False
    err_lower = text.lower()
    return any(t in err_lower for t in _QUOTA_ERROR_TERMS)


def classify_llm_error(error: Exception | str) -> dict:
    """
    Turn a provider error into a plain-English result for the UI.
    kind: "invalid_key" | "model_unavailable" | "quota" | "error"
    """
    text = str(error)
    low = text.lower()
    if (
        "api_key_invalid" in low or "api key not valid" in low or "invalid api key" in low
        or "incorrect api key" in low or "invalid x-api-key" in low or "authentication_error" in low
        or ("401" in low and "unauthorized" in low)
    ):
        return {"kind": "invalid_key", "message": "This API key is not valid. Copy it again from your provider and save it.",
                "retry_after_seconds": None}
    if "permission_denied" in low or ("403" in low and "permission" in low):
        return {"kind": "invalid_key",
                "message": "This key has no access to the API. Enable the Generative Language API for it, or create a new key in Google AI Studio.",
                "retry_after_seconds": None}
    if is_model_unavailable_error(text):
        return {"kind": "model_unavailable", "message": "This model is not available on your plan.",
                "retry_after_seconds": None}
    if any(t in low for t in _QUOTA_ERROR_TERMS):
        secs = extract_retry_seconds(text)
        return {"kind": "quota", "message": f"Quota used up for now. Try again in about {secs} s.",
                "retry_after_seconds": secs}
    return {"kind": "error", "message": f"The provider returned an error: {text[:200]}", "retry_after_seconds": None}


def get_api_keys(llm_settings) -> list[str]:
    """
    Decrypt and return all configured API keys for an LLMSettings row,
    preserving order and deduplicating.
    """
    if not llm_settings:
        return []
    from app.services.crypto import decrypt_for_user

    uid = getattr(llm_settings, "user_id", None)
    keys: list[str] = []
    seen: set[str] = set()

    raw_list = getattr(llm_settings, "encrypted_api_keys", None) or []
    for enc in raw_list:
        if not enc:
            continue
        try:
            plain = decrypt_for_user(enc, uid)
        except Exception:
            continue
        if plain and plain not in seen:
            seen.add(plain)
            keys.append(plain)

    primary_enc = getattr(llm_settings, "encrypted_api_key", None) or ""
    if primary_enc:
        try:
            plain = decrypt_for_user(primary_enc, uid)
            if plain and plain not in seen:
                keys.insert(0, plain)
        except Exception:
            pass

    return keys


class AllKeysQuotaExhaustedError(RuntimeError):
    """Raised when every configured API key is in quota cooldown."""
    def __init__(self, retry_in_seconds: int, last_error: Exception | None = None):
        self.retry_in_seconds = retry_in_seconds
        self.last_error = last_error
        msg = f"429: All API keys exhausted quota. Retry in {retry_in_seconds}s."
        if last_error:
            msg = f"{msg} ({last_error})"
        super().__init__(msg)


async def run_with_key_rotation(
    keys: list[str],
    fn: Callable[[str], Awaitable[T]],
) -> T:
    """
    Execute `await fn(api_key)` using the first available key.
    If a key hits a 429 / quota error, mark it in cooldown and rotate to the
    next available key until one succeeds or all keys are exhausted.
    """
    available = [k for k in keys if is_quota_available(k)]
    if not available:
        raise AllKeysQuotaExhaustedError(shortest_cooldown_seconds(keys))

    last_exc: Exception | None = None
    for key in available:
        try:
            return await fn(key)
        except Exception as exc:
            if is_quota_error(exc):
                block_quota(key, extract_retry_seconds(str(exc)))
                last_exc = exc
                continue
            raise

    raise AllKeysQuotaExhaustedError(shortest_cooldown_seconds(keys), last_exc)


def get_llm(provider: str, api_key: str, model_name: str | None = None):
    """
    Returns a LangChain chat model for the given provider.
    Called by the agent orchestrator in Phase 3.
    """
    model = effective_model(provider, model_name)

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=model, api_key=api_key)

    if provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=model, api_key=api_key)

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        # Few retries: the library's default backs off for minutes on a 429,
        # which looked like "the key does not work". Our key rotation and
        # circuit breaker handle quota instead.
        return ChatGoogleGenerativeAI(model=model, google_api_key=api_key, max_retries=1, timeout=60)

    raise ValueError(f"Unknown LLM provider: {provider!r}. Must be 'anthropic', 'openai', or 'gemini'.")
