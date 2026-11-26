"""Chrome for Orbit web on the same computer: loopback only, tab in the current window by default, new window on request,
Orbit profiles, Guest, validation and idempotent retries. A fake driver stands in for Playwright; the real one runs with
ORBIT_TEST_PLAYWRIGHT=1. Writes shared/fixtures/local-chrome-contract.json with ORBIT_UPDATE_FIXTURES=1."""
import json
import os
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from orbit import local_chrome
from orbit.main import app
from task_helpers import install_identity
FIXTURE = Path(__file__).resolve().parents[2] / "shared/fixtures/local-chrome-contract.json"
class FakeDriver:
    def __init__(self): self.calls = []; self.open_profiles = set(); self.fail = False
    async def navigate(self, key, url):
        if self.fail: raise RuntimeError("chrome crashed")
        if key in self.open_profiles: self.calls.append((key, url, "navigate")); return "same_tab"
        return await self.open(key, url, False)
    async def open(self, key, url, new_window):
        if self.fail: raise RuntimeError("chrome crashed")
        self.calls.append((key, url, new_window))
        if key not in self.open_profiles: self.open_profiles.add(key); return "new"
        return "new" if new_window else "current"
    async def shutdown(self): pass
@pytest.fixture
def driver(monkeypatch, tmp_path):
    monkeypatch.setenv("ORBIT_CHROME_DATA_DIR", str(tmp_path / "profiles"))
    fake = FakeDriver()
    monkeypatch.setattr(local_chrome, "HOST", local_chrome.ChromeHost(fake))
    return fake
@pytest.fixture
def local(driver):
    install_identity()
    with TestClient(app, client=("127.0.0.1", 50123)) as client: yield client
    app.dependency_overrides.clear()
@pytest.fixture
def remote(driver):
    install_identity()
    with TestClient(app, client=("192.168.1.20", 50123)) as client: yield client
    app.dependency_overrides.clear()
LOCAL_ORIGIN = {"Origin": "http://127.0.0.1:5173"}
def open_(client, headers=LOCAL_ORIGIN, operation=None, **body):
    return client.post("/api/chrome/open", headers=headers, json={"operationId": operation or str(uuid4()), **body})
RECORD = []
def record(name, request, reply):
    RECORD.append({"name": name, "request": {k: v for k, v in request.items() if k != "operationId"}, "status": reply.status_code, "response": reply.json()})
def test_open_starts_orbit_chrome_then_uses_a_tab_in_the_current_window(local, driver):
    first = open_(local, action="open", url="music.amazon.com")
    assert first.status_code == 200, first.text
    record("first open launches Chrome", {"action": "open", "url": "music.amazon.com"}, first)
    assert first.json()["window"] == "new" and first.json()["profile"] == "Orbit" and first.json()["url"] == "https://music.amazon.com"
    second = open_(local, action="open", url="https://example.com")
    record("next open is a tab in the current window", {"action": "open", "url": "https://example.com"}, second)
    assert second.json()["window"] == "current" and "new tab in the current Chrome window" in second.json()["message"]
    assert driver.calls[-1] == ("orbit", "https://example.com", False)
def test_new_window_when_asked(local, driver):
    open_(local, action="open", url="https://example.com")
    reply = open_(local, action="new_window", url="https://example.org")
    record("new window when asked", {"action": "new_window", "url": "https://example.org"}, reply)
    assert reply.json()["window"] == "new" and driver.calls[-1] == ("orbit", "https://example.org", True)
def test_navigate_stays_in_the_current_tab(local, driver):
    open_(local, action="open", url="https://www.amazon.in")
    reply = open_(local, action="navigate", url="https://www.amazon.in/s?k=iphone+18+price")
    record("navigate loads in the current tab", {"action": "navigate", "url": "https://www.amazon.in/s?k=iphone+18+price"}, reply)
    assert reply.json()["window"] == "same_tab" and reply.json()["message"].startswith("Loaded in the current tab") and driver.calls[-1] == ("orbit", "https://www.amazon.in/s?k=iphone+18+price", "navigate")
    assert open_(local, action="navigate").status_code == 422 and open_(local, action="navigate", query="iphone").status_code == 422
def test_navigate_without_an_earlier_tab_opens_one(local, driver):
    reply = open_(local, action="navigate", url="https://example.com")
    assert reply.json()["window"] == "new" and "closed" in reply.json()["message"]
def test_named_profile_is_created_once_and_remembered_for_current(local, driver):
    reply = open_(local, action="open", url="https://example.com", mode="profile", profile="Work")
    record("named profile", {"action": "open", "url": "https://example.com", "mode": "profile", "profile": "Work"}, reply)
    assert reply.json()["profile"] == "Work" and reply.json()["createdProfile"] is True
    again = open_(local, action="new_tab", url="https://example.org")
    assert again.json()["profile"] == "Work" and driver.calls[-1][0] == "work"
    status = local.get("/api/chrome/status", headers=LOCAL_ORIGIN).json()
    record("status lists profiles", {}, local.get("/api/chrome/status", headers=LOCAL_ORIGIN))
    assert status["available"] is True and {"id": "work", "name": "Work"} in status["profiles"] and status["profiles"][0]["name"] == "Orbit"
    default = open_(local, action="open", url="https://example.net", mode="default")
    assert default.json()["profile"] == "Orbit"
def test_guest_and_search(local, driver):
    guest = open_(local, action="open", url="https://example.com", mode="guest")
    assert guest.json()["profile"] == "Guest" and driver.calls[-1][0] is None
    search = open_(local, action="search", query="prime music jazz")
    record("search", {"action": "search", "query": "prime music jazz"}, search)
    assert search.json()["url"] == "https://www.google.com/search?q=prime+music+jazz"
@pytest.mark.parametrize("body", [
    {"action": "open", "url": "javascript:alert(1)"}, {"action": "open", "url": "https://u:p@example.com"}, {"action": "open", "url": "https://exa mple.com"},
    {"action": "open", "url": "https://example.com:99999"}, {"action": "open", "url": "file:///etc/passwd"}, {"action": "search", "query": "x", "url": "https://a.com"},
    {"action": "open", "query": "x"}, {"action": "open", "mode": "profile"}, {"action": "open", "profile": "Work"}, {"action": "open", "mode": "profile", "profile": "!!!"},
    {"action": "close_tab"}, {"action": "open", "extra": True}])
def test_invalid_requests_are_refused_before_chrome(local, driver, body):
    reply = open_(local, **body)
    assert reply.status_code == 422, reply.text
    assert driver.calls == []
def test_only_this_computer_may_open_chrome(remote, driver):
    reply = open_(remote, action="open", url="https://example.com")
    record("another computer is refused", {"action": "open", "url": "https://example.com"}, reply)
    assert reply.status_code == 403 and reply.json()["detail"]["code"] == "not_local" and driver.calls == []
    assert remote.get("/api/chrome/status").json()["available"] is False
def test_a_page_on_another_origin_is_refused(local, driver):
    reply = open_(local, headers={"Origin": "https://evil.example"}, action="open", url="https://example.com")
    assert reply.status_code == 403 and driver.calls == []
def test_retries_return_the_original_result(local, driver):
    operation = str(uuid4())
    first = open_(local, operation=operation, action="open", url="https://example.com")
    again = open_(local, operation=operation, action="open", url="https://example.com")
    assert again.json() == first.json() and len(driver.calls) == 1
    other = open_(local, operation=operation, action="open", url="https://example.org")
    assert other.status_code == 409 and other.json()["detail"]["code"] == "operation_reused"
def test_a_chrome_failure_is_reported(local, driver):
    driver.fail = True
    reply = open_(local, action="open", url="https://example.com")
    record("Chrome failure", {"action": "open", "url": "https://example.com"}, reply)
    assert reply.status_code == 502 and reply.json()["detail"]["code"] == "chrome_failed"
def test_turned_off(local, driver, monkeypatch):
    monkeypatch.setenv("ORBIT_LOCAL_CHROME", "off")
    assert open_(local, action="open", url="https://example.com").status_code == 503
    assert local.get("/api/chrome/status", headers=LOCAL_ORIGIN).json()["available"] is False
def test_write_contract_fixture():
    """Runs last in this file: the recorded responses are the contract the web client replays."""
    current = {"description": "Recorded from backend/tests/test_local_chrome.py (ORBIT_UPDATE_FIXTURES=1). Replayed by frontends/web/scripts/check-browser.mjs. Android and macOS open Chrome natively and don't call this API.", "cases": RECORD}
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1": FIXTURE.write_text(json.dumps(current, indent=1) + "\n")
    else:
        assert FIXTURE.exists(), "Write the fixture with ORBIT_UPDATE_FIXTURES=1."
        stored = json.loads(FIXTURE.read_text())
        assert [case["name"] for case in stored["cases"]] == [case["name"] for case in RECORD] and [case["status"] for case in stored["cases"]] == [case["status"] for case in RECORD], "The responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
@pytest.mark.skipif(os.getenv("ORBIT_TEST_PLAYWRIGHT") != "1", reason="launches real Chrome (set ORBIT_TEST_PLAYWRIGHT=1)")
@pytest.mark.playwright
def test_real_chrome_tab_then_window(tmp_path, monkeypatch):
    import asyncio
    monkeypatch.setenv("ORBIT_CHROME_DATA_DIR", str(tmp_path))
    driver = local_chrome.PlaywrightDriver()
    async def run():
        try:
            assert await driver.open("orbit", "https://example.com", False) == "new"
            assert await driver.open("orbit", "https://example.org", False) == "current"
            assert await driver.open("orbit", "https://example.net", True) == "new"
            assert await driver.navigate("orbit", "https://example.com/?same") == "same_tab"
            context = driver.contexts["orbit"]
            windows = set()
            for page in context.pages:
                session = await context.new_cdp_session(page); windows.add((await session.send("Browser.getWindowForTarget"))["windowId"]); await session.detach()
            assert len(context.pages) == 3 and len(windows) == 2 and any(page.url.endswith("?same") for page in context.pages)
        finally: await driver.shutdown()
    asyncio.run(run())
