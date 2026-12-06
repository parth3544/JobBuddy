"""
Lightweight per-user Redis + in-process L1 response cache.

Designed for eventual consistency (short TTLs: 45s-120s) with O(1) per-user
invalidation via a Redis version counter (`jobbuddy:ver:{user_id}`).
Never raises if Redis is unavailable (falls back to L1 or direct DB).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any

from app.services.search_flags import redis_client

# Small in-process L1 cache: {full_key: (expires_at, data)}
_L1: dict[str, tuple[float, Any]] = {}
_L1_MAX = 500
_L1_VER: dict[str, str] = {}


def _ver_key(user_id: str) -> str:
    return f"jobbuddy:ver:{user_id}"


def _build_key(user_id: str, namespace: str, subkey: str) -> str:
    suffix = hashlib.sha1(subkey.encode("utf-8")).hexdigest()[:12] if subkey else "0"
    return f"jb:u:{user_id}:{namespace}:{suffix}"


def _get_ver_sync(user_id: str) -> str:
    try:
        v = redis_client().get(_ver_key(user_id))
        if v:
            _L1_VER[user_id] = str(v)
            return str(v)
    except Exception:
        pass
    return _L1_VER.get(user_id, "0")


def _cache_get_sync(user_id: str, namespace: str, subkey: str = "") -> Any | None:
    key = _build_key(user_id, namespace, subkey)
    l1_key = f"{_L1_VER.get(user_id, '0')}:{key}"

    l1 = _L1.get(l1_key)
    if l1 and l1[0] > time.monotonic():
        return l1[1]

    try:
        ver_raw, payload_raw = redis_client().mget([_ver_key(user_id), key])
        ver = str(ver_raw) if ver_raw else "0"
        _L1_VER[user_id] = ver
        if payload_raw is not None:
            envelope = json.loads(payload_raw)
            if isinstance(envelope, dict) and envelope.get("_v") == ver and "d" in envelope:
                data = envelope["d"]
                _l1_put(f"{ver}:{key}", data, 15.0)
                return data
    except Exception:
        pass
    return None


def _l1_put(key: str, data: Any, ttl_sec: float) -> None:
    if len(_L1) >= _L1_MAX:
        _L1.pop(next(iter(_L1)), None)
    _L1[key] = (time.monotonic() + ttl_sec, data)


def _cache_set_sync(user_id: str, namespace: str, value: Any, ttl_sec: int, subkey: str = "") -> None:
    ver = _L1_VER.get(user_id) or _get_ver_sync(user_id)
    key = _build_key(user_id, namespace, subkey)
    _l1_put(f"{ver}:{key}", value, min(float(ttl_sec), 20.0))
    try:
        envelope = json.dumps({"_v": ver, "d": value}, default=str)
        redis_client().set(key, envelope, ex=ttl_sec)
    except Exception:
        pass


def invalidate_user_cache_sync(user_id: str) -> None:
    """Bump user's cache version in O(1) so all stale keys are bypassed."""
    try:
        new_ver = str(redis_client().incr(_ver_key(user_id)))
        _L1_VER[user_id] = new_ver
    except Exception:
        cur = _L1_VER.get(user_id, "0")
        _L1_VER[user_id] = str(int(cur) + 1) if cur.isdigit() else "1"
    prefix = f":u:{user_id}:"
    for k in [k for k in _L1 if prefix in k]:
        _L1.pop(k, None)


async def user_cache_get(user_id: str, namespace: str, subkey: str = "") -> Any | None:
    return await asyncio.to_thread(_cache_get_sync, user_id, namespace, subkey)


async def user_cache_set(
    user_id: str, namespace: str, value: Any, ttl_sec: int = 60, subkey: str = ""
) -> None:
    await asyncio.to_thread(_cache_set_sync, user_id, namespace, value, ttl_sec, subkey)


async def invalidate_user_cache(user_id: str) -> None:
    await asyncio.to_thread(invalidate_user_cache_sync, user_id)
