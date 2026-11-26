"""One isolated Playwright MCP child process per browser session.

The MCP stdio client must be entered and exited in the same task, so each
session owns a worker task that holds the connection and serialises calls.
"""
import asyncio
import json
import os
import shutil
import time
from contextlib import asynccontextmanager
from uuid import uuid4
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from .config import CONTRACT, LIMITS, SETTINGS, BrowserError, schema_hashes, session_root, test_allow
from .egress import EgressProxy

_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "USER", "LOGNAME", "SHELL", "PLAYWRIGHT_BROWSERS_PATH")
CHROME_ARGS = [
    "--disable-quic",  # HTTP/3 over UDP would not use the proxy
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",  # no local DNS; the proxy resolves
    "--disable-background-networking",
]


def playwright_args(proxy_port, folder):
    config = folder / "playwright.json"
    config.write_text(json.dumps({"browser": {"launchOptions": {"args": CHROME_ARGS}}}))
    return ["--yes", f"{SETTINGS['package']}@{SETTINGS['version']}", "--isolated", "--headless",
            "--browser", os.getenv("ORBIT_BROWSER_CHANNEL", SETTINGS["browser"]),
            "--proxy-server", f"http://127.0.0.1:{proxy_port}", "--proxy-bypass", "<-loopback>",
            "--block-service-workers", "--no-webmcp", "--output-dir", str(folder / "out"),
            "--timeout-action", "5000", "--timeout-navigation", "30000", "--viewport-size", "1280x800",
            "--config", str(config)]


@asynccontextmanager
async def stdio_connector(proxy_port, folder):
    npx = shutil.which("npx")
    if not npx:
        raise BrowserError("unavailable", "Node.js (npx) isn't installed on the Orbit server.", 503)
    env = {key: os.environ[key] for key in _ENV_KEYS if key in os.environ}
    params = StdioServerParameters(command=npx, args=playwright_args(proxy_port, folder), env=env, cwd=str(folder))
    with open(os.devnull, "w") as quiet:
        async with stdio_client(params, errlog=quiet) as (read, write):
            async with ClientSession(read, write) as session:
                yield session


# Tests replace this with an in-memory MCP server.
CONNECTOR = stdio_connector
EXPECTED = schema_hashes(CONTRACT["tools"])


def verify_tools(tools):
    found = {tool.name: tool.inputSchema for tool in tools}
    missing = sorted(set(EXPECTED) - set(found))
    changed = sorted(name for name, value in schema_hashes({k: found[k] for k in EXPECTED if k in found}).items() if value != EXPECTED[name])
    if missing or changed:
        raise BrowserError("unavailable", "The installed Playwright MCP tools don't match Orbit's pinned version"
                           + (f" (missing: {', '.join(missing)})" if missing else "")
                           + (f" (changed: {', '.join(changed)})" if changed else "") + ".", 503)


def _unwrap(error):
    """MCP's task groups wrap errors; surface Orbit's own explanation when present."""
    if isinstance(error, BrowserError):
        return error
    for child in getattr(error, "exceptions", ()):
        found = _unwrap(child)
        if isinstance(found, BrowserError):
            return found
    return error


class BrowserSession:
    def __init__(self, uid):
        self.uid, self.id = uid, str(uuid4())
        self.status = "starting"
        self.created_at = self.used_at = time.time()
        self.lock = asyncio.Lock()
        self.url = self.title = ""
        self.snapshot = ""
        self.refs = {}
        self.screenshot = None
        self.grants = {}
        self.dialog = None  # an open confirm/prompt/beforeunload dialog: {kind, message}
        self.model_screenshots = False  # the user allowed the assistant to see screenshots (card button, this session only)
        self.screenshot_requested = False
        self.screenshots_decided_via = None  # card, voice or typed: how the user answered the screenshot question
        self.log = []
        self.error = None
        self.closing_reason = None
        self.folder = session_root() / self.id
        self.proxy = None
        self._queue = asyncio.Queue()
        self._task = None
        self._ready = None

    @property
    def expires_at(self): return self.created_at + LIMITS["lifetimeSeconds"]
    @property
    def idle_expires_at(self): return self.used_at + LIMITS["idleSeconds"]
    def touch(self): self.used_at = time.time()

    def record(self, operation, summary, status="ok"):
        self.log = (self.log + [{"at": time.time(), "operation": operation, "summary": summary[:200], "status": status}])[-10:]

    async def start(self):
        self.folder.mkdir(mode=0o700)
        (self.folder / "out").mkdir(mode=0o700)
        self.proxy = await EgressProxy(allow=test_allow()).start()
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run())
        try:
            await asyncio.wait_for(asyncio.shield(self._ready), LIMITS["startTimeoutSeconds"])
        except asyncio.TimeoutError:
            await self.close("failed")
            raise BrowserError("unavailable", "The browser didn't start in time. Try again.", 503) from None
        except BrowserError:
            await self.close("failed"); raise
        except Exception:
            await self.close("failed")
            raise BrowserError("unavailable", "The browser couldn't start on the Orbit server. Check Node.js and Chrome.", 503) from None
        self.status = "ready"

    async def _run(self):
        try:
            async with CONNECTOR(self.proxy.port, self.folder) as mcp:
                await mcp.initialize()
                verify_tools((await mcp.list_tools()).tools)
                self._ready.set_result(True)
                while (item := await self._queue.get()) is not None:
                    name, args, future = item
                    try:
                        result = await asyncio.wait_for(mcp.call_tool(name, args), LIMITS["toolTimeoutSeconds"])
                        if not future.done(): future.set_result(result)
                    except Exception as error:
                        if not future.done(): future.set_exception(error)
                        if isinstance(error, asyncio.TimeoutError):
                            break  # the MCP stream may be out of step; don't reuse it
        except Exception as error:
            if self._ready and not self._ready.done():
                self._ready.set_exception(_unwrap(error))
            self.error = "The browser stopped unexpectedly."
        finally:
            while not self._queue.empty():
                item = self._queue.get_nowait()
                if item and not item[2].done():
                    item[2].set_exception(BrowserError("session_closed", "The browser session closed.", 409))
            if self.status not in ("closed", "expired", "failed"):
                self.status = "failed" if self.error else "closed"

    async def call(self, name, args):
        if self.status not in ("ready", "busy") or not self._task or self._task.done():
            raise BrowserError("session_closed", "The browser session closed. Start a new one.", 409)
        future = asyncio.get_running_loop().create_future()
        await self._queue.put((name, args, future))
        return await future

    async def close(self, reason="closed"):
        if self.status in ("closed", "expired", "failed") and (not self._task or self._task.done()):
            self._cleanup(); return
        self.closing_reason = reason
        if self._task and not self._task.done():
            try:
                if self.status in ("ready", "busy"):
                    await asyncio.wait_for(self.call("browser_close", {}), 5)
            except Exception:
                pass
            await self._queue.put(None)
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 10)
            except (asyncio.TimeoutError, Exception):
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
        self.status = reason if reason in ("expired", "failed") else "closed"
        self._cleanup()

    def _cleanup(self):
        self.snapshot, self.refs, self.screenshot, self.grants = "", {}, None, {}
        self.dialog, self.model_screenshots, self.screenshot_requested, self.screenshots_decided_via = None, False, False, None
        if self.proxy:
            asyncio.ensure_future(self.proxy.stop()); self.proxy = None
        shutil.rmtree(self.folder, ignore_errors=True)


class SessionManager:
    def __init__(self):
        self.sessions = {}
        self._reaper = None
        self._starting = set()
        self.on_close = None  # (uid, session_id) -> None, set by the gateway

    def _closed(self, session):
        if self.on_close:
            try:
                self.on_close(session.uid, session.id)
            except Exception:
                pass

    def get(self, uid):
        session = self.sessions.get(uid)
        return session if session and session.status in ("starting", "ready", "busy") else None

    async def start(self, uid):
        existing = self.get(uid)
        if existing:
            return existing, False
        if uid in self._starting:
            raise BrowserError("session_busy", "The browser is already starting.", 409)
        active = [s for s in self.sessions.values() if s.status in ("starting", "ready", "busy")]
        if len(active) + len(self._starting) >= LIMITS["sessionsPerProcess"]:
            raise BrowserError("unavailable", "Orbit's browser is at capacity. Try again in a few minutes.", 503)
        self._starting.add(uid)
        try:
            session = BrowserSession(uid)
            self.sessions[uid] = session
            await session.start()
            return session, True
        finally:
            self._starting.discard(uid)

    async def close(self, uid, reason="closed"):
        session = self.sessions.get(uid)
        if session:
            await session.close(reason)
            self._closed(session)
        return session

    async def reap(self):
        now = time.time()
        for uid, session in list(self.sessions.items()):
            if session.status in ("ready", "busy") and not session.lock.locked() and (now > session.expires_at or now > session.idle_expires_at):
                await session.close("expired")
                self._closed(session)
            elif session.status == "failed" and session.proxy:
                await session.close("failed")
                self._closed(session)
            elif session.status in ("closed", "expired", "failed") and now - session.used_at > 3600:
                self.sessions.pop(uid, None)

    async def run_reaper(self):
        while True:
            await asyncio.sleep(15)
            try:
                await self.reap()
            except Exception:
                pass

    def start_reaper(self):
        if not self._reaper or self._reaper.done():
            self._reaper = asyncio.create_task(self.run_reaper())

    async def shutdown(self):
        if self._reaper:
            self._reaper.cancel()
            await asyncio.gather(self._reaper, return_exceptions=True)
        await asyncio.gather(*(session.close("closed") for session in self.sessions.values()), return_exceptions=True)
        for session in self.sessions.values():
            self._closed(session)
        self.sessions.clear()


def cleanup_orphans():
    root = session_root()
    for child in root.iterdir():
        shutil.rmtree(child, ignore_errors=True)


MANAGER = SessionManager()
