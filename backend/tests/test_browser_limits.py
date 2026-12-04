"""Container-wide Chromium limit (app/services/browser_limits.py). No real browser is started."""
import asyncio

import pytest

import app.services.browser_limits as bl


class FakeBrowser:
    def __init__(self):
        self._handlers = []

    def once(self, event, handler):
        assert event == "disconnected"
        self._handlers.append(handler)

    def disconnect(self):
        for h in self._handlers:
            h()


class FakePlaywright:
    def __init__(self):
        self.launch_args = []
        self.chromium = self

    async def launch(self, headless=True, args=None, **kw):
        self.launch_args.append(args)
        return FakeBrowser()


@pytest.fixture
def low_memory(monkeypatch, tmp_path):
    monkeypatch.setenv("LOW_MEMORY_MODE", "true")
    monkeypatch.setattr(bl, "_LOCK_PATH", str(tmp_path / "chromium.lock"))
    yield
    bl._lock_fd = None


def test_low_memory_allows_one_browser_and_frees_on_disconnect(low_memory, monkeypatch):
    monkeypatch.setattr(bl, "ACQUIRE_TIMEOUT_SEC", 1)
    pw = FakePlaywright()

    async def scenario():
        first = await bl.launch_chromium(pw, args=["--foo"])
        with pytest.raises(bl.BrowserSlotTimeout):
            await asyncio.to_thread(bl._acquire_blocking, 1)
        first.disconnect()               # close() or crash frees the slot
        second = await bl.launch_chromium(pw)
        second.disconnect()

    asyncio.run(scenario())
    assert "--renderer-process-limit=1" in pw.launch_args[0]
    assert "--foo" in pw.launch_args[0]


def test_slot_is_released_when_launch_fails(low_memory):
    class Broken(FakePlaywright):
        async def launch(self, **kw):
            raise RuntimeError("chromium missing")

    async def scenario():
        with pytest.raises(RuntimeError):
            await bl.launch_chromium(Broken())
        ok = await bl.launch_chromium(FakePlaywright())  # would time out if the slot leaked
        ok.disconnect()

    asyncio.run(scenario())


def test_normal_mode_allows_several(monkeypatch):
    monkeypatch.delenv("LOW_MEMORY_MODE", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    pw = FakePlaywright()

    async def scenario():
        browsers = [await bl.launch_chromium(pw) for _ in range(bl.MAX_BROWSERS)]
        for b in browsers:
            b.disconnect()

    asyncio.run(scenario())
    assert "--renderer-process-limit=1" not in pw.launch_args[0]
