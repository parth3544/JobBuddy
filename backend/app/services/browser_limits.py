"""
One place to start headless Chromium, with a hard limit on how many run at once.

WHY
Each Chromium costs ~150-250 MB. On Render's free plan ONE 512 MB container runs
uvicorn, the embedded Celery worker and every browser. Nine code paths launched
Chromium on their own (cloud auto-apply, apply-portal resolver, PDF render,
scrapers), only one had a cap (4), and the worker runs 2 tasks at once — so a
bulk auto-apply or a scan with a PDF preview started 2+ browsers and the
instance was killed: "Ran out of memory (used over 512MB)".

HOW
- launch_chromium(pw, ...) replaces pw.chromium.launch(...) everywhere.
- LOW_MEMORY_MODE (or RENDER): ONE browser per container. The lock is a file
  lock, so uvicorn and the Celery worker — separate processes — share it.
  Chromium starts with low-memory flags (one renderer, no GPU, no zygote).
- Otherwise: at most MAX_BROWSERS per process (a thread semaphore).
- The slot is released when the browser disconnects (close() or crash).
"""
from __future__ import annotations

import asyncio
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

MAX_BROWSERS = 3
ACQUIRE_TIMEOUT_SEC = 240
_LOCK_PATH = "/tmp/jobbuddy-chromium.lock"

_LOW_MEMORY_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-zygote",
    "--disable-extensions",
    "--disable-background-networking",
    "--renderer-process-limit=1",
    "--js-flags=--max-old-space-size=192",
]


def low_memory_mode() -> bool:
    return (
        os.environ.get("LOW_MEMORY_MODE", "").lower() in ("1", "true", "yes")
        or os.environ.get("RENDER", "").lower() in ("1", "true", "yes")
    )


def scraping_browser_disabled() -> bool:
    """
    True on low-memory hosts: job-board scrapers must not open Chromium there.

    One heavy page (Indeed's anti-bot JS, Google results) in a browser, next to
    uvicorn and the worker, pushed the 512 MB instance over the limit and got
    it killed mid-scan. Scrapers fall back to their HTTP/API paths instead;
    cloud auto-apply and PDF rendering still use the one browser slot.
    """
    return low_memory_mode()


class BrowserSlotTimeout(RuntimeError):
    """No browser slot became free in time (another browser is still running)."""


_thread_slots = threading.BoundedSemaphore(MAX_BROWSERS)
_file_lock = threading.Lock()   # serializes this process's use of the lock file
_lock_fd: int | None = None
_held_since: float = 0.0
STALE_SLOT_SEC = 600  # no browser task runs this long; a holder this old leaked its slot


def _acquire_blocking(timeout: float = ACQUIRE_TIMEOUT_SEC) -> None:
    global _lock_fd, _held_since
    if not low_memory_mode() or fcntl is None:
        if not _thread_slots.acquire(timeout=timeout):
            raise BrowserSlotTimeout("all browser slots busy")
        return
    deadline = time.monotonic() + timeout
    if _lock_fd is not None and time.monotonic() - _held_since > STALE_SLOT_SEC:
        logger.warning("browser slot held for over %ss; releasing a leaked slot", STALE_SLOT_SEC)
        _release()
    if not _file_lock.acquire(timeout=timeout):
        raise BrowserSlotTimeout("browser slot busy in this process")
    fd = os.open(_LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _lock_fd = fd
            _held_since = time.monotonic()
            return
        except BlockingIOError:
            if time.monotonic() > deadline:
                os.close(fd)
                _file_lock.release()
                raise BrowserSlotTimeout("browser slot busy in another process")
            time.sleep(0.5)


def _release() -> None:
    global _lock_fd
    if not low_memory_mode():
        try:
            _thread_slots.release()
        except ValueError:
            pass
        return
    fd, _lock_fd = _lock_fd, None
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
            _file_lock.release()


def _merge_args(extra: list[str] | None) -> list[str]:
    base = list(_LOW_MEMORY_ARGS) if low_memory_mode() else ["--no-sandbox", "--disable-dev-shm-usage"]
    for a in extra or []:
        if a not in base:
            base.append(a)
    return base


async def launch_chromium(pw, headless: bool = True, args: list[str] | None = None, **kwargs):
    """Drop-in for `await pw.chromium.launch(...)` with the container-wide limit."""
    await asyncio.to_thread(_acquire_blocking)
    released = False

    def release_once(*_):
        nonlocal released
        if not released:
            released = True
            _release()

    try:
        browser = await pw.chromium.launch(headless=headless, args=_merge_args(args), **kwargs)
    except BaseException:
        release_once()
        raise
    browser.once("disconnected", release_once)
    return browser
