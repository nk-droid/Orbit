"""Per-account hourly and daily Maps counters (SQLite) and a process-wide concurrency cap. Only counts are stored, never queries or locations."""
import asyncio
import time
from contextlib import asynccontextmanager
from orbit import reminders
from . import LIMITS, MapsError
_semaphore: asyncio.Semaphore | None = None
def clock() -> float: return time.time()
def charge(uid: str):
    now = clock()
    with reminders.database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS maps_usage (uid TEXT NOT NULL, at REAL NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS maps_usage_uid ON maps_usage(uid, at)")
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("DELETE FROM maps_usage WHERE at<?", (now - 86400,))
            hour = db.execute("SELECT COUNT(*) FROM maps_usage WHERE uid=? AND at>?", (uid, now - 3600)).fetchone()[0]
            day = db.execute("SELECT COUNT(*) FROM maps_usage WHERE uid=?", (uid,)).fetchone()[0]
            if hour >= LIMITS["perHour"] or day >= LIMITS["perDay"]:
                db.execute("ROLLBACK")
                raise MapsError("rate_limited", "You've reached Orbit's Maps limit for now. Try again later.", 429)
            db.execute("INSERT INTO maps_usage VALUES (?,?)", (uid, now)); db.execute("COMMIT")
        except MapsError: raise
        except Exception:
            if db.in_transaction: db.execute("ROLLBACK")
            raise
@asynccontextmanager
async def slot():
    global _semaphore
    if _semaphore is None: _semaphore = asyncio.Semaphore(LIMITS["concurrent"])
    async with _semaphore: yield
