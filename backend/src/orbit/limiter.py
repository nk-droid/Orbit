"""Per-provider concurrency limits for outgoing integration calls (spec: .kiro/specs/parallel-tools §4.3).

Every call to Notion, GitHub, Google Workspace or Google Maps takes a slot for its (provider, account, connection), so
parallel requests from any device or source share one cap. Approved changes also take an `approved` slot. A read that a
provider rate-limits with a short wait hint is retried once; approved changes are never retried here.
In-process asyncio only (decision D1): no queue, no extra process.
"""
import asyncio
import contextvars
import json
from contextlib import asynccontextmanager
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
CONFIG = json.loads((ROOT / "shared/config/parallel.json").read_text())
PROVIDERS = CONFIG["providers"]
_slots: dict = {}
_stats: dict = {}  # in-flight counters, read by tests
def _semaphore(provider, uid, connection, kind):
    loop = asyncio.get_running_loop()  # semaphores belong to one event loop; tests run several
    key = (id(loop), provider, uid, connection or "", kind)
    found = _slots.get(key)
    if found is None or found[0] is not loop:
        limits = PROVIDERS[provider]
        size = limits["approvedRuns" if kind == "approved" else "inFlight"]
        found = _slots[key] = (loop, asyncio.Semaphore(max(1, int(size))))
    return found[1]
def in_flight(provider, uid=None, connection=None, kind="call"):
    return _stats.get((provider, uid, connection or "", kind), {"now": 0, "peak": 0})
def reset_stats(): _stats.clear()
@asynccontextmanager
async def slot(provider, uid, connection=None, kind="call"):
    """Holds one of the provider's slots for this account and connection while the body runs."""
    async with _semaphore(provider, uid, connection, kind):
        stat = _stats.setdefault((provider, uid, connection or "", kind), {"now": 0, "peak": 0})
        stat["now"] += 1; stat["peak"] = max(stat["peak"], stat["now"])
        try: yield
        finally: stat["now"] -= 1
_approved = contextvars.ContextVar("orbit_approved_run", default=None)
@asynccontextmanager
async def approved(provider, uid, connection=None):
    """An approved change: holds the provider's approved-run slot, and marks the task so transports can tell (Google doesn't
    hold a call slot while a change waits on the user's confirmation)."""
    async with slot(provider, uid, connection, "approved"):
        token = _approved.set(provider)
        try: yield
        finally: _approved.reset(token)
def in_approved_run(provider): return _approved.get() == provider
def retry_after(error):
    """The provider's wait hint in seconds from a rate_limited error, or None."""
    detail = getattr(error, "detail", None)
    if not isinstance(detail, dict) or detail.get("code") != "rate_limited": return None
    wait = detail.get("retryAfterSeconds")
    return float(wait) if isinstance(wait, (int, float)) and wait >= 0 else None
async def read_with_retry(provider, work, sleep=None):
    """Runs a read; on rate_limited with a hint of at most maxWaitSeconds, waits and runs it once more. Never for approved changes."""
    try: return await work()
    except Exception as error:
        wait = retry_after(error)
        if wait is None or wait > PROVIDERS[provider]["maxWaitSeconds"]: raise
    await (sleep or asyncio.sleep)(wait)
    return await work()
def wait_hint(headers=None, value=None):
    """retryAfterSeconds from Retry-After / x-ratelimit-reset headers or a provider's retry_after_seconds field."""
    import time
    head = {str(key).lower(): str(item) for key, item in (headers or {}).items()}
    if head.get("retry-after", "").strip().isdigit(): return float(head["retry-after"])
    reset = head.get("x-ratelimit-reset", "")
    if reset.isdigit(): return max(0.0, float(reset) - time.time())
    if isinstance(value, (int, float)) and value >= 0: return float(value)
    return None
def rate_limited(error_class, message, wait=None):
    """A rate_limited error carrying retryAfterSeconds when the provider said how long to wait."""
    error = error_class("rate_limited", message, 429)
    if wait is not None: error.detail["retryAfterSeconds"] = round(wait, 1)
    return error
