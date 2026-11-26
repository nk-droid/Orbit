"""Chrome for Orbit web on the same computer (docs/integrations/browser-actions.md).
A web page can't open a browser window from code, so Orbit web asks this backend, which drives Google Chrome on the same
computer with Playwright: a new tab in the most recently used window by default, or a new window when asked. Profiles are
Orbit's own Chrome profiles under ORBIT_CHROME_DATA_DIR (Chrome doesn't allow automating the everyday profiles), so a
site the user signs in to there stays signed in. Only requests that come from this computer (loopback address and
loopback Origin) are served. Orbit only opens pages here; it doesn't read them.
"""
import asyncio
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote_plus, urlsplit
from uuid import UUID
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from orbit.accounts import Account, current_account
from orbit.devices import problem
router = APIRouter(prefix="/api/chrome", tags=["chrome"])
Owner = Annotated[Account, Depends(current_account)]
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
DEFAULT_PROFILE = "Orbit"
REPLAY_SECONDS = 600
NOT_LOCAL = "Orbit web opens Chrome only when it runs on the same computer as Orbit's server. Use the card to open the page in this browser."
CONTROL = re.compile(r"[\x00-\x20\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
def data_dir() -> Path: return Path(os.getenv("ORBIT_CHROME_DATA_DIR") or Path(__file__).resolve().parents[2] / ".data/chrome-profiles")
def profile_key(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:40]
    if not key: raise problem(422, "invalid_profile", "Use a profile name with letters or numbers.")
    return key
def web_url(raw: str) -> str:
    text = raw.strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*:", text, re.I): text = "https://" + text
    try: parts = urlsplit(text); port = parts.port
    except ValueError: raise problem(422, "invalid_url", "Use a valid HTTP/HTTPS address.") from None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or CONTROL.search(text) or len(text) > 2048 or parts.username or parts.password or (port is not None and not 0 < port < 65536):
        raise problem(422, "invalid_url", "Use a valid HTTP/HTTPS address.")
    return text
class OpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: UUID
    action: Literal["open", "search", "new_tab", "new_window", "navigate"]
    mode: Literal["current", "default", "profile", "guest"] = "current"
    profile: str | None = Field(default=None, min_length=1, max_length=60)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    query: str | None = Field(default=None, min_length=1, max_length=512)
class PlaywrightDriver:
    """Real Chrome through Playwright. One persistent context per Orbit profile, plus one Guest-like context without storage."""
    def __init__(self): self.pw = None; self.contexts = {}; self.guest_browser = None; self.last_page = {}
    async def _playwright(self):
        if self.pw is None:
            from playwright.async_api import async_playwright
            self.pw = await async_playwright().start()
        return self.pw
    async def _context(self, key):
        context = self.contexts.get(key)
        if context is not None and context.pages: return context, False
        if context is not None: await context.close()
        pw = await self._playwright()
        args = ["--no-first-run", "--no-default-browser-check"]
        if key is None:
            if self.guest_browser is None or not self.guest_browser.is_connected(): self.guest_browser = await pw.chromium.launch(channel="chrome", headless=False, args=args)
            context = await self.guest_browser.new_context(no_viewport=True)
        else:
            folder = data_dir() / key; folder.mkdir(parents=True, exist_ok=True)
            context = await pw.chromium.launch_persistent_context(str(folder), channel="chrome", headless=False, no_viewport=True, args=args)
        context.on("close", lambda _=None, key=key: self.contexts.get(key) is context and self.contexts.pop(key, None))
        self.contexts[key] = context
        return context, True
    async def navigate(self, key, url):
        """Load url in the tab Orbit opened or loaded last for this profile. Returns "same_tab", or opens a tab when that tab is gone."""
        page = self.last_page.get(key)
        context = self.contexts.get(key)
        if page is not None and context is not None and not page.is_closed() and page in context.pages:
            await page.goto(url, wait_until="commit", timeout=15000)
            await page.bring_to_front(); return "same_tab"
        return await self.open(key, url, False)
    async def open(self, key, url, new_window):
        """key None is Guest. Returns which window got the page."""
        context, launched = await self._context(key)
        if launched or not context.pages:
            page = context.pages[0] if context.pages else await context.new_page()
            if url: await page.goto(url, wait_until="commit", timeout=15000)
            await page.bring_to_front(); self.last_page[key] = page; return "new"
        session = await context.new_cdp_session(context.pages[0])
        try:
            async with context.expect_page(timeout=10000) as created:
                # newWindow false puts the tab in Chrome's most recently used window: "the same window" the user means.
                await session.send("Target.createTarget", {"url": url or "chrome://newtab/", "newWindow": bool(new_window)})
            page = await created.value
            await page.bring_to_front(); self.last_page[key] = page
        finally: await session.detach()
        return "new" if new_window else "current"
    async def shutdown(self):
        for context in list(self.contexts.values()):
            try: await context.close()
            except Exception: pass
        self.contexts.clear()
        if self.guest_browser is not None:
            try: await self.guest_browser.close()
            except Exception: pass
        if self.pw is not None: await self.pw.stop(); self.pw = None
class ChromeHost:
    def __init__(self, driver=None): self.driver = driver; self.lock = asyncio.Lock(); self.last = {}; self.replays = {}
    def available(self) -> tuple[bool, str]:
        if os.getenv("ORBIT_LOCAL_CHROME", "on").lower() in ("0", "off", "false"): return False, "Chrome from Orbit web is turned off on this server (ORBIT_LOCAL_CHROME)."
        if self.driver is not None: return True, ""
        try: import playwright  # noqa: F401
        except ImportError: return False, "Playwright isn't installed on Orbit's server."
        if sys.platform == "darwin" and not Path("/Applications/Google Chrome.app").exists() and not (Path.home() / "Applications/Google Chrome.app").exists():
            return False, "Google Chrome isn't installed on this Mac."
        return True, ""
    def _driver(self):
        if self.driver is None: self.driver = PlaywrightDriver()
        return self.driver
    def names(self) -> dict[str, str]:
        try: return json.loads((data_dir() / "profiles.json").read_text())
        except (OSError, ValueError): return {}
    def profiles(self) -> list[dict]:
        names = self.names()
        keys = sorted(set(names) | ({path.name for path in data_dir().iterdir() if path.is_dir()} if data_dir().exists() else set()))
        listed = [{"id": key, "name": names.get(key, key)} for key in keys]
        if profile_key(DEFAULT_PROFILE) not in keys: listed.insert(0, {"id": profile_key(DEFAULT_PROFILE), "name": DEFAULT_PROFILE})
        return listed
    def _remember(self, key, name):
        names = self.names()
        if names.get(key) != name:
            names[key] = name; data_dir().mkdir(parents=True, exist_ok=True); (data_dir() / "profiles.json").write_text(json.dumps(names, indent=1))
    async def open(self, uid: str, body: OpenRequest) -> dict:
        digest = hashlib.sha256(body.model_dump_json(exclude={"operationId"}).encode()).hexdigest()
        now = time.time()
        self.replays = {k: v for k, v in self.replays.items() if v[0] > now}
        replay = self.replays.get((uid, str(body.operationId)))
        if replay:
            if replay[1] != digest: raise problem(409, "operation_reused", "That operation ID was already used for a different request.")
            return replay[2]
        if body.action == "search":
            if body.url is not None or not body.query or not body.query.strip(): raise problem(422, "invalid_request", "Use a search query without a URL.")
            url = "https://www.google.com/search?q=" + quote_plus(body.query.strip())
        else:
            if body.query is not None: raise problem(422, "invalid_request", "Use action=search for a search query.")
            if body.action == "navigate" and body.url is None: raise problem(422, "invalid_request", "navigate needs the address to load.")
            url = web_url(body.url) if body.url is not None else ("https://www.google.com/" if body.action == "open" else None)
        if (body.mode == "profile") != (body.profile is not None): raise problem(422, "invalid_request", "Give a profile name with mode=profile, and only then.")
        created = False
        if body.mode == "guest": key, name = None, "Guest"
        elif body.mode == "profile":
            key, name = profile_key(body.profile), body.profile.strip()
            created = key not in self.names() and not (data_dir() / key).exists() and key != profile_key(DEFAULT_PROFILE)
        elif body.mode == "default": key, name = profile_key(DEFAULT_PROFILE), DEFAULT_PROFILE
        else: key, name = self.last.get(uid, (profile_key(DEFAULT_PROFILE), DEFAULT_PROFILE))
        async with self.lock:
            try: window = await (self._driver().navigate(key, url) if body.action == "navigate" else self._driver().open(key, url, body.action == "new_window"))
            except Exception: raise problem(502, "chrome_failed", "Chrome couldn't be opened on this computer. Check that Google Chrome is installed, then try again.") from None
        if key is not None: self._remember(key, name)
        self.last[uid] = (key, name)
        place = {"same_tab": "Loaded in the current tab", "new": "Opened in a new Chrome window", "current": "Opened in a new tab in the current Chrome window"}[window]
        if body.action == "navigate" and window != "same_tab": place += " (the tab Orbit opened before is closed)"
        result = {"status": "opened", "action": body.action, "profile": name, "window": window, "createdProfile": created, "url": url,
                  "message": f"{place} ({name} profile)." if name != "Guest" else f"{place} (Guest)."}
        self.replays[(uid, str(body.operationId))] = (now + REPLAY_SECONDS, digest, result)
        return result
    async def shutdown(self):
        if self.driver is not None and hasattr(self.driver, "shutdown"): await self.driver.shutdown()
HOST = ChromeHost()
def local_only(request: Request):
    host = request.client.host if request.client else ""
    origin = request.headers.get("origin")
    try: origin_host = urlsplit(origin).hostname if origin else None
    except ValueError: origin_host = ""
    if host not in LOOPBACK or (origin is not None and origin_host not in LOOPBACK): raise problem(403, "not_local", NOT_LOCAL)
def private(response: Response): response.headers["Cache-Control"] = "no-store"
@router.get("/status")
def status(request: Request, owner: Owner, response: Response):
    private(response)
    try: local_only(request)
    except Exception: return {"available": False, "local": False, "message": NOT_LOCAL}
    available, reason = HOST.available()
    return {"available": available, "local": True, **({"message": reason} if reason else {}), "profiles": HOST.profiles() if available else [], "guest": available, "newWindow": available,
            "defaultProfile": DEFAULT_PROFILE}
@router.post("/open")
async def open_chrome(body: OpenRequest, request: Request, owner: Owner, response: Response):
    private(response)
    local_only(request)
    available, reason = HOST.available()
    if not available: raise problem(503, "chrome_unavailable", reason)
    return await HOST.open(owner.uid, body)
async def shutdown(): await HOST.shutdown()
