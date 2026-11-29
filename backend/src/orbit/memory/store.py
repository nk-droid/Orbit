"""Storage for conversations, turns and memories (design §7). Text is encrypted at rest; every query is scoped by uid."""
import asyncio
import json
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from fastapi import HTTPException
from orbit.tasks import store as tasks_store
from orbit.workflows.config import cipher

CONFIG = json.loads((Path(__file__).resolve().parents[4] / "shared/config/memory-tool.json").read_text())
LIMITS = CONFIG["limits"]
WINDOWS = CONFIG["windows"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_settings (uid TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0, learn INTEGER NOT NULL DEFAULT 1, offered INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (
  uid TEXT NOT NULL, id TEXT NOT NULL, status TEXT NOT NULL, lease_device TEXT, lease_until TEXT, started_at TEXT NOT NULL,
  last_turn_at TEXT NOT NULL, continue_until TEXT NOT NULL, delete_at TEXT NOT NULL,
  extraction TEXT NOT NULL DEFAULT 'none', claim_id TEXT, claim_device TEXT, claim_until TEXT, extracted_user_turns INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(uid, id));
CREATE TABLE IF NOT EXISTS conversation_turns (
  uid TEXT NOT NULL, conversation_id TEXT NOT NULL, device_id TEXT NOT NULL, seq INTEGER NOT NULL, at TEXT NOT NULL, role TEXT NOT NULL, text_enc TEXT NOT NULL, chars INTEGER NOT NULL,
  PRIMARY KEY(uid, conversation_id, device_id, seq));
CREATE INDEX IF NOT EXISTS conversation_turns_order ON conversation_turns(uid, conversation_id, at);
CREATE TABLE IF NOT EXISTS memories (
  uid TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, category TEXT, text_enc TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0,
  source_by TEXT NOT NULL, source_device TEXT, source_conversation TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_used_at TEXT,
  status TEXT NOT NULL, user_touched INTEGER NOT NULL DEFAULT 0, noticed INTEGER NOT NULL DEFAULT 1, purge_at TEXT,
  PRIMARY KEY(uid, id));
CREATE TABLE IF NOT EXISTS memory_versions (uid TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL, text_enc TEXT NOT NULL, changed_by TEXT NOT NULL, changed_at TEXT NOT NULL, PRIMARY KEY(uid, memory_id, version));
CREATE TABLE IF NOT EXISTS memory_operation_refs (uid TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL, ref TEXT NOT NULL, flag INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY(uid, operation_id));
CREATE TABLE IF NOT EXISTS memory_writes (uid TEXT NOT NULL, at TEXT NOT NULL);
"""

def problem(status: int, code: str, message: str | None = None, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message or CONFIG["errorCodes"].get(code, code), **extra})

def clock(): return tasks_store.clock()
def stamp(value: datetime | None = None) -> str: return tasks_store.stamp(value or clock())
def later(**delta) -> str: return stamp(clock() + timedelta(**delta))
def parse(value: str) -> datetime: return datetime.fromisoformat(value.replace("Z", "+00:00"))

def available() -> bool: return cipher() is not None

def seal(text: str) -> str:
    box = cipher()
    if box is None: raise problem(503, "memory_unavailable")
    return box.encrypt(text.encode()).decode()

def unseal(value: str) -> str:
    box = cipher()
    if box is None: raise problem(503, "memory_unavailable")
    return box.decrypt(value.encode()).decode()

def _prepare():
    """Creates the memory tables if missing (cheap: IF NOT EXISTS)."""
    with tasks_store.database() as db:
        db.execute("PRAGMA secure_delete=ON")
        db.executescript(SCHEMA)
        # Earlier versions kept whole responses here, with conversation and memory text that outlived a delete.
        db.execute("DROP TABLE IF EXISTS memory_operations")
        # Hybrid inference: which model produced a learned fact (on_device or in_cloud). Added after the first release.
        if "source_inference" not in {row[1] for row in db.execute("PRAGMA table_info(memories)")}:
            db.execute("ALTER TABLE memories ADD COLUMN source_inference TEXT")
        # Spoken and typed confirmations: how the user saved a suggestion (card, voice or typed).
        if "confirmed_via" not in {row[1] for row in db.execute("PRAGMA table_info(memories)")}:
            db.execute("ALTER TABLE memories ADD COLUMN confirmed_via TEXT")

@contextmanager
def database():
    _prepare()
    with tasks_store.database() as db:
        db.execute("PRAGMA secure_delete=ON")
        yield db

@contextmanager
def transaction():
    _prepare()
    with tasks_store.transaction() as db:
        db.execute("PRAGMA secure_delete=ON")  # per connection, and every delete runs on this one
        yield db

def settings(db, uid: str) -> dict:
    row = db.execute("SELECT * FROM memory_settings WHERE uid=?", (uid,)).fetchone()
    if row is None:
        return {"enabled": False, "learn": True, "offered": False}
    return {"enabled": bool(row["enabled"]), "learn": bool(row["learn"]), "offered": bool(row["offered"])}

def require_on(db, uid: str):
    if not available(): raise problem(503, "memory_unavailable")
    if not settings(db, uid)["enabled"]: raise problem(403, "memory_off")

def memory_view(row, text: str | None = None) -> dict:
    return {"id": row["id"], "text": text if text is not None else unseal(row["text_enc"]), "kind": row["kind"], "category": row["category"],
            "pinned": bool(row["pinned"]), "status": row["status"], "source": {"by": row["source_by"], "device": row["source_device"], "conversationId": row["source_conversation"], "inference": row["source_inference"] if "source_inference" in row.keys() else None},
            "label": CONFIG["statusLabels"].get(row["source_by"], ""), "confirmedVia": row["confirmed_via"] if "confirmed_via" in row.keys() else None, "createdAt": row["created_at"], "updatedAt": row["updated_at"], "lastUsedAt": row["last_used_at"]}

def active_memories(db, uid: str) -> list[dict]:
    rows = db.execute("SELECT * FROM memories WHERE uid=? AND status='active' ORDER BY rowid", (uid,)).fetchall()
    return [memory_view(row) for row in rows]

def housekeeping(db, uid: str):
    """Lazy expiry (design §5.2, §6.6). Runs inside the caller's transaction."""
    now = stamp()
    # Purge memories forgotten by voice once their undo window has passed.
    db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id IN (SELECT id FROM memories WHERE uid=? AND status='forgotten' AND purge_at<=?)", (uid, uid, now))
    db.execute("DELETE FROM memories WHERE uid=? AND status='forgotten' AND purge_at<=?", (uid, now))
    db.execute("DELETE FROM memory_writes WHERE uid=? AND at<=?", (uid, stamp(clock() - timedelta(hours=2))))
    db.execute("DELETE FROM memory_operation_refs WHERE uid=? AND at<=?", (uid, stamp(clock() - timedelta(hours=WINDOWS["keepHours"]))))
    idle = stamp(clock() - timedelta(minutes=10))
    for row in db.execute("SELECT id, extraction FROM conversations WHERE uid=? AND status='active' AND last_turn_at<=?", (uid, idle)).fetchall():
        db.execute("UPDATE conversations SET status='paused', lease_device=NULL, lease_until=NULL WHERE uid=? AND id=?", (uid, row["id"]))
        mark_extraction(db, uid, row["id"])
    for row in db.execute("SELECT id FROM conversations WHERE uid=? AND status IN ('active','paused') AND continue_until<=?", (uid, now)).fetchall():
        db.execute("UPDATE conversations SET status='closed', lease_device=NULL, lease_until=NULL WHERE uid=? AND id=?", (uid, row["id"]))
        mark_extraction(db, uid, row["id"])
    for row in db.execute("SELECT id FROM conversations WHERE uid=? AND delete_at<=?", (uid, now)).fetchall():
        db.execute("DELETE FROM conversation_turns WHERE uid=? AND conversation_id=?", (uid, row["id"]))
        db.execute("DELETE FROM conversations WHERE uid=? AND id=?", (uid, row["id"]))

HOUSEKEEPING_SECONDS = 600

def housekeeping_all():
    """Expiry for every account, including ones that no longer open Orbit."""
    with transaction() as db:
        uids = db.execute("SELECT uid FROM conversations UNION SELECT uid FROM memories WHERE status='forgotten' UNION SELECT uid FROM memory_operation_refs").fetchall()
        for row in uids: housekeeping(db, row["uid"])

async def run_housekeeping():
    """Runs while the backend is up. main.py also runs housekeeping_all once at startup."""
    while True:
        await asyncio.sleep(HOUSEKEEPING_SECONDS)
        with suppress(Exception): await asyncio.to_thread(housekeeping_all)

def user_turn_count(db, uid: str, conversation_id: str) -> int:
    return db.execute("SELECT COUNT(*) FROM conversation_turns WHERE uid=? AND conversation_id=? AND role='user'", (uid, conversation_id)).fetchone()[0]

def mark_extraction(db, uid: str, conversation_id: str, force: bool = False):
    """Pending when learning is on and there are enough new user turns since the last extraction (design §6.6)."""
    row = db.execute("SELECT * FROM conversations WHERE uid=? AND id=?", (uid, conversation_id)).fetchone()
    if row is None or row["status"] == "forgotten": return
    prefs = settings(db, uid)
    if not (prefs["enabled"] and prefs["learn"]): return
    count = user_turn_count(db, uid, conversation_id)
    fresh = count - row["extracted_user_turns"]
    if count >= LIMITS["extractMinUserTurns"] and fresh > 0 and (force or row["extraction"] in ("none", "done")):
        db.execute("UPDATE conversations SET extraction='pending', claim_id=NULL, claim_device=NULL, claim_until=NULL WHERE uid=? AND id=?", (uid, conversation_id))

def turns(db, uid: str, conversation_id: str, caller: str | None = None) -> list[dict]:
    rows = db.execute("SELECT * FROM conversation_turns WHERE uid=? AND conversation_id=? ORDER BY at, device_id, seq", (uid, conversation_id)).fetchall()
    out = []
    for row in rows:
        ref = tasks_store.device_ref(db, uid, row["device_id"], caller)
        out.append({"role": row["role"], "text": unseal(row["text_enc"]), "at": row["at"], "device": ref})
    return out

def conversation_view(db, uid: str, row, caller: str) -> dict:
    last = db.execute("SELECT device_id FROM conversation_turns WHERE uid=? AND conversation_id=? ORDER BY at DESC, seq DESC LIMIT 1", (uid, row["id"])).fetchone()
    device = tasks_store.device_ref(db, uid, (last["device_id"] if last else row["lease_device"]), caller) if (last or row["lease_device"]) else None
    count = db.execute("SELECT COUNT(*) FROM conversation_turns WHERE uid=? AND conversation_id=?", (uid, row["id"])).fetchone()[0]
    minutes = max(0, int((clock() - parse(row["last_turn_at"])).total_seconds() // 60))
    next_seq = db.execute("SELECT COALESCE(MAX(seq), -1) + 1 FROM conversation_turns WHERE uid=? AND conversation_id=? AND device_id=?", (uid, row["id"], caller)).fetchone()[0]
    return {"id": row["id"], "status": row["status"], "lastDevice": device, "lastTurnAt": row["last_turn_at"], "minutesAgo": minutes,
            "turnCount": count, "continueUntil": row["continue_until"], "leaseHere": row["lease_device"] == caller,
            "autoContinue": minutes < WINDOWS["autoContinueMinutes"], "nextSeq": next_seq}

def replay(db, uid: str, conversation_id: str, caller: str) -> tuple[str, list[dict]]:
    """The framed transcript the continuing device sends as incremental content (design §5.5). Oldest turns dropped first."""
    items = turns(db, uid, conversation_id, caller)
    labels = CONFIG["framing"]["replayRole"]
    lines, used = [], 0
    for item in reversed(items):
        line = f"{labels.get(item['role'], item['role'])}: {item['text']}"
        if used + len(line) + 1 > LIMITS["replayChars"]: break
        lines.append(line); used += len(line) + 1
    lines.reverse()
    kept = items[len(items) - len(lines):] if lines else []
    if not kept: return "", []
    names = []
    for item in kept:
        name = (item["device"] or {}).get("displayName")
        if name and name not in names: names.append(name)
    start, end = parse(kept[0]["at"]), parse(kept[-1]["at"])
    where = f"on {', '.join(names) or 'another device'}, {start.strftime('%H:%M')}–{end.strftime('%H:%M')} UTC"
    header = CONFIG["framing"]["replay"].replace("{where}", where)
    return header + "\n" + "\n".join(lines), kept
