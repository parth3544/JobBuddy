"""
Settings routes — manage the user's LLM provider and API key.

The API key is encrypted before storing (see services/crypto.py).
When reading back settings we return the provider and model but NEVER
the raw key — only a masked hint so the user knows a key is saved.
"""
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.profile import LLMSettings
from app.services.crypto import encrypt_for_user, decrypt_for_user

router = APIRouter()

SUPPORTED_PROVIDERS = {"anthropic", "openai", "gemini"}
# Anthropic has no embedding API — require openai or gemini for RAG to work
EMBEDDING_CAPABLE_PROVIDERS = {"openai", "gemini"}

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-6",
    "openai": "gpt-4o",
    "gemini": "gemini-2.5-flash",  # Best available on free-tier AI Studio keys
}

CURATED_MODELS: dict[str, list[dict[str, str]]] = {
    # Gemini 1.5 models were shut down by Google and always return 404 — removed.
    # "free_tier" marks models a free AI Studio key can normally call.
    "gemini": [
        {"id": "gemini-2.5-flash",      "label": "Gemini 2.5 Flash (recommended, free tier)", "free_tier": True},
        {"id": "gemini-2.5-flash-lite", "label": "Gemini 2.5 Flash-Lite (fastest, free tier)", "free_tier": True},
        {"id": "gemini-2.0-flash",      "label": "Gemini 2.0 Flash (free tier)", "free_tier": True},
        {"id": "gemini-2.0-flash-lite", "label": "Gemini 2.0 Flash-Lite (free tier)", "free_tier": True},
        {"id": "gemini-2.5-pro",        "label": "Gemini 2.5 Pro (paid plan or very low free limits)", "free_tier": False},
    ],
    "openai": [
        {"id": "gpt-4o",      "label": "GPT-4o (Recommended)"},
        {"id": "gpt-4o-mini", "label": "GPT-4o Mini"},
        {"id": "gpt-4.1",     "label": "GPT-4.1"},
        {"id": "o3-mini",     "label": "o3-mini"},
    ],
    "anthropic": [
        {"id": "claude-sonnet-4-6",          "label": "Claude Sonnet 4.6 (Recommended)"},
        {"id": "claude-opus-4-6",            "label": "Claude Opus 4.6"},
        {"id": "claude-haiku-4-5-20251001",  "label": "Claude Haiku 4.5"},
    ],
}


def _mask_key(raw: str) -> str:
    return raw[:4] + "..." + raw[-4:] if len(raw) > 8 else "****"


class LLMSettingsRequest(BaseModel):
    provider: str      # "anthropic" | "openai" | "gemini"
    api_key: str | None = None
    api_keys: list[str] | None = None
    model_name: str | None = None


class AddLLMKeyRequest(BaseModel):
    api_key: str


class LLMSettingsResponse(BaseModel):
    provider: str
    model_name: str
    api_key_hint: str  # e.g. "sk-...abc1" — primary key hint
    api_key_hints: list[str] = []  # all configured key hints in rotation order
    embedding_capable: bool
    # Set when the saved model cannot be used (e.g. a retired Gemini model).
    model_warning: str | None = None


def _llm_to_response(s: LLMSettings) -> LLMSettingsResponse:
    from app.agent.llm_client import get_api_keys, effective_model, normalize_model_id
    keys = get_api_keys(s)
    hints = [_mask_key(k) for k in keys]
    saved = normalize_model_id(s.model_name)
    used = effective_model(s.provider, s.model_name)
    warning = None
    if saved and saved != used:
        warning = f"{saved} is no longer available. JobBuddy uses {used} instead. Pick a model below to change it."
    return LLMSettingsResponse(
        provider=s.provider,
        model_name=used,
        api_key_hint=hints[0] if hints else "****",
        api_key_hints=hints,
        embedding_capable=s.provider in EMBEDDING_CAPABLE_PROVIDERS,
        model_warning=warning,
    )


@router.get("/llm", response_model=LLMSettingsResponse)
async def get_llm_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.provider or not s.encrypted_api_key:
        raise HTTPException(status_code=404, detail="No LLM settings saved yet")
    return _llm_to_response(s)


@router.put("/llm", response_model=LLMSettingsResponse)
async def save_llm_settings(
    body: LLMSettingsRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Provider must be one of {SUPPORTED_PROVIDERS}")

    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()

    # Collect & deduplicate submitted keys (supports single api_key or list api_keys)
    raw_keys: list[str] = []
    seen: set[str] = set()
    for candidate in [*(body.api_keys or []), *([body.api_key] if body.api_key else [])]:
        k = candidate.strip()
        if k and k not in seen:
            seen.add(k)
            raw_keys.append(k)

    model = body.model_name or DEFAULT_MODELS.get(body.provider)

    if not raw_keys:
        # Allow updating model_name on the already-configured provider without re-entering keys
        if s and s.provider == body.provider and s.encrypted_api_key:
            s.model_name = model
            await db.commit()
            return _llm_to_response(s)
        raise HTTPException(status_code=400, detail="At least one API key is required")

    encrypted_list = [encrypt_for_user(k, current_user.id) for k in raw_keys]

    if s:
        s.provider = body.provider
        s.encrypted_api_key = encrypted_list[0]
        s.encrypted_api_keys = encrypted_list
        s.model_name = model
    else:
        s = LLMSettings(
            user_id=current_user.id,
            provider=body.provider,
            encrypted_api_key=encrypted_list[0],
            encrypted_api_keys=encrypted_list,
            model_name=model,
        )
        db.add(s)

    await db.commit()
    return _llm_to_response(s)


@router.post("/llm/keys", response_model=LLMSettingsResponse)
async def add_llm_key(
    body: AddLLMKeyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Append an additional API key to the user's rotation pool."""
    new_key = body.api_key.strip()
    if not new_key:
        raise HTTPException(status_code=400, detail="API key cannot be empty")

    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.provider or not s.encrypted_api_key:
        raise HTTPException(status_code=400, detail="Save your LLM provider settings first")

    from app.agent.llm_client import get_api_keys
    existing_plain = get_api_keys(s)
    if new_key in existing_plain:
        raise HTTPException(status_code=400, detail="This API key is already in your rotation pool")

    updated_plain = [*existing_plain, new_key]
    encrypted_list = [encrypt_for_user(k, current_user.id) for k in updated_plain]
    s.encrypted_api_key = encrypted_list[0]
    s.encrypted_api_keys = encrypted_list
    await db.commit()
    return _llm_to_response(s)


@router.delete("/llm/keys/{index}", response_model=LLMSettingsResponse)
async def delete_llm_key(
    index: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove an API key by index from the rotation pool (at least 1 key must remain)."""
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.provider or not s.encrypted_api_key:
        raise HTTPException(status_code=404, detail="No LLM settings saved yet")

    from app.agent.llm_client import get_api_keys
    existing_plain = get_api_keys(s)
    if index < 0 or index >= len(existing_plain):
        raise HTTPException(status_code=404, detail="Key index out of range")
    if len(existing_plain) <= 1:
        raise HTTPException(status_code=400, detail="Cannot remove the only remaining API key")

    remaining = [k for i, k in enumerate(existing_plain) if i != index]
    encrypted_list = [encrypt_for_user(k, current_user.id) for k in remaining]
    s.encrypted_api_key = encrypted_list[0]
    s.encrypted_api_keys = encrypted_list
    await db.commit()
    return _llm_to_response(s)


@router.get("/models")
async def list_available_models(
    provider: str = "gemini",
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Return available models for the given provider.
    For Gemini, queries Google's models.list API when a key is saved,
    falling back to the curated list if offline or no key is configured.
    """
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Provider must be one of {SUPPORTED_PROVIDERS}")

    if provider == "gemini":
        result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
        s = result.scalar_one_or_none()
        candidate_keys: list[str] = []
        if s and s.provider == "gemini" and s.encrypted_api_key:
            from app.agent.llm_client import get_api_keys
            candidate_keys.extend(get_api_keys(s))
        if settings.gemini_api_key and settings.gemini_api_key.strip():
            candidate_keys.append(settings.gemini_api_key.strip())

        if candidate_keys:
            import httpx
            for key in candidate_keys:
                try:
                    async with httpx.AsyncClient(timeout=5.0) as client:
                        resp = await client.get(
                            f"{GEMINI_API}/models",
                            params={"key": key, "pageSize": 200},
                        )
                    if resp.status_code == 200:
                        live_models = gemini_text_models(resp.json().get("models", []))
                        if live_models:
                            return {"provider": "gemini", "models": live_models, "source": "live"}
                except Exception:
                    continue

    return {
        "provider": provider,
        "models": CURATED_MODELS.get(provider, []),
        "source": "curated",
    }


GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"

# Not chat/text models, or not usable for form answers.
_NON_TEXT_MODEL_RE = re.compile(
    r"(tts|image|embedding|aqa|live|audio|native|computer-use|robotics|veo|imagen|learnlm)", re.I
)


def gemini_text_models(items: list[dict]) -> list[dict]:
    """
    Filter Google's models.list to text models that support generateContent,
    free-tier models first (best first), then the rest newest first.
    """
    from app.agent.llm_client import GEMINI_FREE_TIER_MODELS, RETIRED_GEMINI_MODELS

    out: list[dict] = []
    for m in items:
        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        model_id = (m.get("name") or "").removeprefix("models/")
        if not model_id.startswith("gemini") or _NON_TEXT_MODEL_RE.search(model_id):
            continue
        if model_id in RETIRED_GEMINI_MODELS:
            continue
        free = model_id in GEMINI_FREE_TIER_MODELS
        display = m.get("displayName") or model_id
        out.append({
            "id": model_id,
            "label": f"{display} ({model_id})" + (" — free tier" if free else ""),
            "free_tier": free,
        })

    def rank(x: dict):
        if x["free_tier"]:
            return (0, GEMINI_FREE_TIER_MODELS.index(x["id"]), "")
        preview = "preview" in x["id"] or "exp" in x["id"]
        return (2 if preview else 1, 0, "".join(chr(255 - ord(c)) for c in x["id"]))  # newest id first

    out.sort(key=rank)
    return out


async def _gemini_try(client, key: str, model: str) -> tuple[bool, str]:
    """One tiny generateContent call. Returns (ok, error_text)."""
    try:
        r = await client.post(
            f"{GEMINI_API}/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": "Reply with OK"}]}],
                  "generationConfig": {"maxOutputTokens": 8}},
        )
    except Exception as exc:  # network
        return False, f"network error: {type(exc).__name__}"
    if r.status_code == 200:
        return True, ""
    try:
        err = r.json().get("error", {})
        return False, f"{r.status_code} {err.get('status', '')}: {err.get('message', '')}"
    except Exception:
        return False, f"{r.status_code}: {r.text[:300]}"


class LLMTestRequest(BaseModel):
    model_name: str | None = None   # test this model instead of the saved one
    auto_switch: bool = True        # if the model is not on the plan, save a working one


class LLMTestResult(BaseModel):
    status: str                     # "ok" | "invalid_key" | "model_unavailable" | "quota" | "error"
    message: str
    model_name: str                 # the model that was tested
    suggested_model: str | None = None
    switched_to: str | None = None
    retry_after_seconds: int | None = None
    key_results: list[dict] = []    # [{"key_hint", "status"}] — never the key itself


@router.post("/llm/test", response_model=LLMTestResult)
async def test_llm_settings(
    body: LLMTestRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Make one tiny call with each saved key and explain the result in plain English.
    For Gemini, when the model is not on the key's plan, find a free-tier model
    that works and (by default) switch to it.
    """
    from app.agent.llm_client import (
        GEMINI_FREE_TIER_MODELS, classify_llm_error, effective_model, get_api_keys, get_llm,
    )

    body = body or LLMTestRequest()
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_api_key:
        raise HTTPException(status_code=404, detail="Add an API key first.")
    keys = get_api_keys(s)[:5]
    model = effective_model(s.provider, body.model_name or s.model_name)

    key_results: list[dict] = []
    classified: list[dict] = []
    if s.provider == "gemini":
        import httpx
        async with httpx.AsyncClient(timeout=30.0) as client:
            for k in keys:
                ok, err = await _gemini_try(client, k, model)
                c = {"kind": "ok", "message": "", "retry_after_seconds": None} if ok else classify_llm_error(err)
                classified.append(c)
                key_results.append({"key_hint": _mask_key(k), "status": c["kind"]})

            if any(c["kind"] == "ok" for c in classified):
                return LLMTestResult(status="ok", message=f"Your key works with {model}.",
                                     model_name=model, key_results=key_results)

            if any(c["kind"] == "model_unavailable" for c in classified):
                usable_key = next(k for k, c in zip(keys, classified) if c["kind"] == "model_unavailable")
                available: list[str] = []
                try:
                    lr = await client.get(f"{GEMINI_API}/models", params={"key": usable_key, "pageSize": 200})
                    if lr.status_code == 200:
                        available = [m["id"] for m in gemini_text_models(lr.json().get("models", []))]
                except Exception:
                    pass
                candidates = [m for m in GEMINI_FREE_TIER_MODELS if m != model and (not available or m in available)]
                for cand in candidates:
                    ok, _ = await _gemini_try(client, usable_key, cand)
                    if ok:
                        switched = None
                        if body.auto_switch:
                            s.model_name = cand
                            await db.commit()
                            switched = cand
                        return LLMTestResult(
                            status="model_unavailable",
                            message=(f"{model} is not available on your plan. "
                                     + (f"Switched to {cand}, which works with your key." if switched
                                        else f"Use {cand} instead.")),
                            model_name=model, suggested_model=cand, switched_to=switched,
                            key_results=key_results,
                        )
                return LLMTestResult(
                    status="model_unavailable",
                    message=f"{model} is not available on your plan, and no free-tier Gemini model answered. "
                            "Create a new key in Google AI Studio.",
                    model_name=model, key_results=key_results,
                )
    else:
        from langchain_core.messages import HumanMessage
        for k in keys:
            try:
                await get_llm(s.provider, k, model).ainvoke([HumanMessage(content="Reply with OK")])
                c = {"kind": "ok", "message": "", "retry_after_seconds": None}
            except Exception as exc:
                c = classify_llm_error(exc)
            classified.append(c)
            key_results.append({"key_hint": _mask_key(k), "status": c["kind"]})
        if any(c["kind"] == "ok" for c in classified):
            return LLMTestResult(status="ok", message=f"Your key works with {model}.",
                                 model_name=model, key_results=key_results)

    # Nothing worked: report the most useful reason (quota beats invalid key —
    # a key that hit its quota is a valid key).
    for kind in ("quota", "model_unavailable", "invalid_key", "error"):
        c = next((c for c in classified if c["kind"] == kind), None)
        if c:
            return LLMTestResult(status=kind, message=c["message"], model_name=model,
                                 retry_after_seconds=c.get("retry_after_seconds"), key_results=key_results)
    return LLMTestResult(status="error", message="No API key to test.", model_name=model, key_results=key_results)


async def get_user_llm_settings(user_id, db: AsyncSession) -> LLMSettings | None:
    """Helper used by profile and apply routes to fetch decrypted settings."""
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == user_id))
    return result.scalar_one_or_none()


# ── SerpAPI key (optional, for Google Jobs) ───────────────────────────────────

class SerpApiKeyRequest(BaseModel):
    api_key: str


class SerpApiKeyResponse(BaseModel):
    configured: bool
    api_key_hint: str


@router.get("/serpapi", response_model=SerpApiKeyResponse)
async def get_serpapi_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_serpapi_key:
        return SerpApiKeyResponse(configured=False, api_key_hint="")
    hint = "****..." + decrypt_for_user(s.encrypted_serpapi_key, current_user.id)[-4:]
    return SerpApiKeyResponse(configured=True, api_key_hint=hint)


@router.put("/serpapi")
async def save_serpapi_key(
    body: SerpApiKeyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    encrypted = encrypt_for_user(body.api_key, current_user.id)
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_serpapi_key = encrypted
    else:
        # Create a minimal row — LLM provider fields will be filled later
        db.add(LLMSettings(
            user_id=current_user.id,
            provider="",
            encrypted_api_key="",
            encrypted_serpapi_key=encrypted,
        ))
    await db.commit()
    hint = "****..." + body.api_key[-4:] if len(body.api_key) >= 4 else "****"
    return SerpApiKeyResponse(configured=True, api_key_hint=hint)


@router.delete("/serpapi")
async def delete_serpapi_key(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_serpapi_key = None
        await db.commit()
    return {"deleted": True}


# ── LinkedIn session cookie (li_at) ──────────────────────────────────────────

class LinkedInCookieRequest(BaseModel):
    li_at: str   # The li_at session cookie value from browser


class LinkedInCookieResponse(BaseModel):
    configured: bool
    hint: str   # e.g. "AQE...abc1" — first 4 + last 4


@router.get("/linkedin-cookie", response_model=LinkedInCookieResponse)
async def get_linkedin_cookie(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_linkedin_cookie:
        return LinkedInCookieResponse(configured=False, hint="")
    raw = decrypt_for_user(s.encrypted_linkedin_cookie, current_user.id)
    hint = raw[:4] + "…" + raw[-4:] if len(raw) > 8 else "****"
    return LinkedInCookieResponse(configured=True, hint=hint)


@router.put("/linkedin-cookie")
async def save_linkedin_cookie(
    body: LinkedInCookieRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not body.li_at.strip():
        raise HTTPException(status_code=400, detail="li_at cookie value is required")
    encrypted = encrypt_for_user(body.li_at.strip(), current_user.id)
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_linkedin_cookie = encrypted
    else:
        db.add(LLMSettings(
            user_id=current_user.id, provider="", encrypted_api_key="",
            encrypted_linkedin_cookie=encrypted,
        ))
    await db.commit()
    hint = body.li_at[:4] + "…" + body.li_at[-4:] if len(body.li_at) > 8 else "****"
    return LinkedInCookieResponse(configured=True, hint=hint)


@router.delete("/linkedin-cookie")
async def delete_linkedin_cookie(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_linkedin_cookie = None
        await db.commit()
    return {"deleted": True}


# ── AccioJobs session token ───────────────────────────────────────────────────
# AccioJobs is an authenticated campus portal. The Chrome extension extracts
# the JWT from localStorage (key: "token") and sends it here for storage.
# The backend scraper replays the internal API using this token.

class AccioJobsTokenRequest(BaseModel):
    token: str


class AccioJobsTokenResponse(BaseModel):
    configured: bool
    hint: str   # first 6 + "…" + last 4 chars


@router.get("/acciojobs-token", response_model=AccioJobsTokenResponse)
async def get_acciojobs_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_acciojobs_token:
        return AccioJobsTokenResponse(configured=False, hint="")
    raw = decrypt_for_user(s.encrypted_acciojobs_token, current_user.id)
    hint = raw[:6] + "…" + raw[-4:] if len(raw) > 10 else "****"
    return AccioJobsTokenResponse(configured=True, hint=hint)


@router.put("/acciojobs-token")
async def save_acciojobs_token(
    body: AccioJobsTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not body.token.strip():
        raise HTTPException(status_code=400, detail="AccioJobs token is required")
    encrypted = encrypt_for_user(body.token.strip(), current_user.id)
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_acciojobs_token = encrypted
    else:
        db.add(LLMSettings(
            user_id=current_user.id, provider="", encrypted_api_key="",
            encrypted_acciojobs_token=encrypted,
        ))
    await db.commit()
    hint = body.token[:6] + "…" + body.token[-4:] if len(body.token) > 10 else "****"
    return AccioJobsTokenResponse(configured=True, hint=hint)


@router.delete("/acciojobs-token")
async def delete_acciojobs_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_acciojobs_token = None
        await db.commit()
    return {"deleted": True}


# ── Wellfound Bearer token ────────────────────────────────────────────────────

class WellfoundTokenRequest(BaseModel):
    token: str

class WellfoundTokenResponse(BaseModel):
    configured: bool
    hint: str


@router.get("/wellfound-token", response_model=WellfoundTokenResponse)
async def get_wellfound_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_wellfound_token:
        return WellfoundTokenResponse(configured=False, hint="")
    raw = decrypt_for_user(s.encrypted_wellfound_token, current_user.id)
    hint = raw[:6] + "…" + raw[-4:] if len(raw) > 10 else "****"
    return WellfoundTokenResponse(configured=True, hint=hint)


@router.put("/wellfound-token")
async def save_wellfound_token(
    body: WellfoundTokenRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not body.token.strip():
        raise HTTPException(status_code=400, detail="Wellfound token is required")
    encrypted = encrypt_for_user(body.token.strip(), current_user.id)
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_wellfound_token = encrypted
    else:
        db.add(LLMSettings(
            user_id=current_user.id, provider="", encrypted_api_key="",
            encrypted_wellfound_token=encrypted,
        ))
    await db.commit()
    hint = body.token[:6] + "…" + body.token[-4:] if len(body.token) > 10 else "****"
    return WellfoundTokenResponse(configured=True, hint=hint)


@router.delete("/wellfound-token")
async def delete_wellfound_token(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_wellfound_token = None
        await db.commit()
    return {"deleted": True}


# ── Telegram notifications ────────────────────────────────────────────────────

class TelegramSettingsRequest(BaseModel):
    bot_token: str
    chat_id: str


class TelegramSettingsResponse(BaseModel):
    configured: bool
    chat_id: str
    bot_token_hint: str   # first 4 + last 4 chars


@router.get("/telegram", response_model=TelegramSettingsResponse)
async def get_telegram_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s or not s.encrypted_telegram_bot_token:
        return TelegramSettingsResponse(configured=False, chat_id="", bot_token_hint="")
    raw = decrypt_for_user(s.encrypted_telegram_bot_token, current_user.id)
    hint = raw[:4] + "..." + raw[-4:] if len(raw) > 8 else "****"
    return TelegramSettingsResponse(configured=True, chat_id=s.telegram_chat_id or "", bot_token_hint=hint)


@router.put("/telegram", response_model=TelegramSettingsResponse)
async def save_telegram_settings(
    body: TelegramSettingsRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.telegram_bot import (
        resolve_public_base_url,
        set_telegram_webhook_async,
        telegram_webhook_secret,
    )

    if not body.bot_token.strip() or not body.chat_id.strip():
        raise HTTPException(status_code=400, detail="Both bot_token and chat_id are required")
    raw_token = body.bot_token.strip()
    encrypted = encrypt_for_user(raw_token, current_user.id)
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_telegram_bot_token = encrypted
        s.telegram_chat_id = body.chat_id.strip()
    else:
        db.add(LLMSettings(
            user_id=current_user.id, provider="", encrypted_api_key="",
            encrypted_telegram_bot_token=encrypted,
            telegram_chat_id=body.chat_id.strip(),
        ))
    await db.commit()

    base_url = resolve_public_base_url(str(request.base_url))
    if base_url:
        webhook_url = f"{base_url}/telegram/webhook/{telegram_webhook_secret(str(current_user.id))}"
        await set_telegram_webhook_async(raw_token, webhook_url)

    hint = raw_token[:4] + "..." + raw_token[-4:] if len(raw_token) > 8 else "****"
    return TelegramSettingsResponse(configured=True, chat_id=body.chat_id.strip(), bot_token_hint=hint)


@router.delete("/telegram")
async def delete_telegram_settings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if s:
        s.encrypted_telegram_bot_token = None
        s.telegram_chat_id = None
        await db.commit()
    return {"deleted": True}


@router.post("/verify/{integration}")
async def verify_integration(
    integration: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Live health check for a saved platform integration (serpapi, linkedin,
    wellfound, acciojobs, telegram). Never exposes raw decrypted tokens.
    """
    import httpx

    result = await db.execute(select(LLMSettings).where(LLMSettings.user_id == current_user.id))
    s = result.scalar_one_or_none()
    if not s:
        return {"ok": False, "status": "missing", "detail": "Not configured yet."}

    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
        if integration == "serpapi":
            if not s.encrypted_serpapi_key:
                return {"ok": False, "status": "missing", "detail": "No SerpAPI key saved."}
            key = decrypt_for_user(s.encrypted_serpapi_key, current_user.id)
            resp = await client.get("https://serpapi.com/account.json", params={"api_key": key})
            if resp.status_code == 200:
                data = resp.json()
                left = data.get("total_searches_left")
                return {"ok": True, "status": "valid", "detail": f"Valid ({left} searches left)." if left is not None else "Valid SerpAPI key."}
            return {"ok": False, "status": "invalid", "detail": f"SerpAPI returned HTTP {resp.status_code}."}

        if integration == "telegram":
            if not s.encrypted_telegram_bot_token:
                return {"ok": False, "status": "missing", "detail": "No Telegram bot token saved."}
            tok = decrypt_for_user(s.encrypted_telegram_bot_token, current_user.id)
            resp = await client.get(f"https://api.telegram.org/bot{tok}/getMe")
            if resp.status_code == 200 and resp.json().get("ok"):
                uname = (resp.json().get("result") or {}).get("username", "bot")
                return {"ok": True, "status": "valid", "detail": f"Connected as @{uname}."}
            return {"ok": False, "status": "invalid", "detail": "Telegram rejected the bot token."}

        if integration == "linkedin":
            if not s.encrypted_linkedin_cookie:
                return {"ok": False, "status": "missing", "detail": "No LinkedIn li_at cookie saved."}
            li_at = decrypt_for_user(s.encrypted_linkedin_cookie, current_user.id)
            resp = await client.get(
                "https://www.linkedin.com/feed/",
                headers={"Cookie": f"li_at={li_at}", "User-Agent": "Mozilla/5.0"},
            )
            if resp.status_code == 200:
                return {"ok": True, "status": "valid", "detail": "LinkedIn session cookie is active."}
            return {"ok": False, "status": "expired", "detail": "LinkedIn cookie looks expired or redirected to login."}

        if integration == "wellfound":
            if not s.encrypted_wellfound_token:
                return {"ok": False, "status": "missing", "detail": "No Wellfound session saved."}
            tok = decrypt_for_user(s.encrypted_wellfound_token, current_user.id)
            headers = {"User-Agent": "Mozilla/5.0"}
            if "=" in tok:
                headers["Cookie"] = tok
            else:
                headers["Authorization"] = f"Bearer {tok}"
            resp = await client.get("https://wellfound.com/jobs", headers=headers)
            if resp.status_code < 400:
                return {"ok": True, "status": "valid", "detail": "Wellfound session accepted."}
            return {"ok": False, "status": "expired", "detail": f"Wellfound returned HTTP {resp.status_code}."}

        if integration == "acciojobs":
            if not s.encrypted_acciojobs_token:
                return {"ok": False, "status": "missing", "detail": "No AccioJobs token saved."}
            tok = decrypt_for_user(s.encrypted_acciojobs_token, current_user.id)
            if len(tok) >= 20:
                return {"ok": True, "status": "saved", "detail": "AccioJobs token format looks valid."}
            return {"ok": False, "status": "invalid", "detail": "AccioJobs token looks too short."}

    raise HTTPException(status_code=400, detail=f"Unknown integration: {integration}")
