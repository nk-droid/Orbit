"""Routes for session memory (/api/conversations) and long-term memory (/api/memory). Design §8.

Every route needs a verified account and an active device credential. The backend never calls a model: automatic learning
runs on a client, and this module only checks and stores what it proposes (design §6.6).
"""
import hashlib
import json
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from orbit.accounts import Account, current_account
from orbit.confirmations import Via
from orbit.devices import CurrentDevice
from orbit.memory import guard
from orbit.memory.store import (CONFIG, LIMITS, WINDOWS, active_memories, available, clock, conversation_view, database, housekeeping, later,
                                mark_extraction, memory_view, parse, problem, replay, require_on, seal, settings, stamp, transaction, turns, unseal,
                                user_turn_count)

Owner = Annotated[Account, Depends(current_account)]
conversations = APIRouter(prefix="/api/conversations", tags=["memory"])
memory = APIRouter(prefix="/api/memory", tags=["memory"])
Kind = Literal["preference", "person", "place", "routine", "fact"]

def private(response: Response): response.headers["Cache-Control"] = "no-store"

def remembered(db, uid: str, operation_id: str, body: dict):
    """Idempotent replay of a create-style request. Returns what the first request made, or None if the operation is new.
    Only its ID is stored, never text, so deleting a conversation or a memory leaves no copy behind."""
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    row = db.execute("SELECT * FROM memory_operation_refs WHERE uid=? AND operation_id=?", (uid, operation_id)).fetchone()
    if row is None: return None, digest
    if row["request_hash"] != digest: raise problem(409, "operation_conflict", "That operation ID was already used for a different request.")
    return row, digest

def save_operation(db, uid, operation_id, digest, ref: str, flag: bool):
    db.execute("INSERT INTO memory_operation_refs VALUES (?,?,?,?,?,?)", (uid, operation_id, digest, ref, int(flag), stamp()))

# ----- settings --------------------------------------------------------------------------------------------------
class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    learn: bool | None = None
    offered: bool | None = None

@memory.get("/settings")
def get_settings(owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with database() as db:
        return {"available": available(), **settings(db, owner.uid)}

@memory.post("/settings")
def set_settings(body: SettingsBody, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    if not available(): raise problem(503, "memory_unavailable")
    with transaction() as db:
        current = settings(db, owner.uid)
        merged = {key: (getattr(body, key) if getattr(body, key) is not None else current[key]) for key in ("enabled", "learn", "offered")}
        db.execute("INSERT INTO memory_settings (uid, enabled, learn, offered, updated_at) VALUES (?,?,?,?,?) ON CONFLICT(uid) DO UPDATE SET enabled=excluded.enabled, learn=excluded.learn, offered=excluded.offered, updated_at=excluded.updated_at",
                   (owner.uid, int(merged["enabled"]), int(merged["learn"]), int(merged["offered"]), stamp()))
        if not merged["learn"] or not merged["enabled"]:
            db.execute("UPDATE conversations SET extraction='skipped', claim_id=NULL WHERE uid=? AND extraction IN ('pending','claimed')", (owner.uid,))
        return {"available": True, **merged}

# ----- conversations ---------------------------------------------------------------------------------------------
def load_conversation(db, uid: str, conversation_id: str):
    row = db.execute("SELECT * FROM conversations WHERE uid=? AND id=?", (uid, conversation_id)).fetchone()
    if row is None: raise problem(404, "not_found")
    return row

@conversations.get("/current")
def current(owner: Owner, device: CurrentDevice, response: Response):
    """The latest conversation that can still be continued, on any of this account's devices."""
    private(response)
    with transaction() as db:
        housekeeping(db, owner.uid)
        if not available() or not settings(db, owner.uid)["enabled"]: return {"conversation": None}
        row = db.execute("SELECT * FROM conversations WHERE uid=? AND status IN ('active','paused') AND continue_until>? ORDER BY last_turn_at DESC LIMIT 1", (owner.uid, stamp())).fetchone()
        if row is None or db.execute("SELECT COUNT(*) FROM conversation_turns WHERE uid=? AND conversation_id=?", (owner.uid, row["id"])).fetchone()[0] == 0:
            return {"conversation": None}
        return {"conversation": conversation_view(db, owner.uid, row, device.id)}

def start_result(db, uid: str, conversation_id: str, device_id: str, continued: bool) -> dict:
    row = db.execute("SELECT * FROM conversations WHERE uid=? AND id=? AND status!='forgotten'", (uid, conversation_id)).fetchone()
    if row is None: raise problem(409, "not_continuable", "That conversation can no longer be continued. Start fresh.")
    text, kept = replay(db, uid, conversation_id, device_id) if continued else ("", [])
    return {"conversation": conversation_view(db, uid, row, device_id), "replay": text, "turns": kept}

class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: UUID
    continueId: str | None = Field(default=None, alias="continue", max_length=64)

@conversations.post("")
def start(body: StartBody, owner: Owner, device: CurrentDevice, response: Response):
    """Start a new conversation, or continue one (taking its lease). Continuing returns the framed replay (design §5.5)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        housekeeping(db, owner.uid)
        stored, digest = remembered(db, owner.uid, str(body.operationId), {"continue": body.continueId, "device": device.id})
        if stored is not None: return start_result(db, owner.uid, stored["ref"], device.id, bool(stored["flag"]))
        now = stamp()
        if body.continueId:
            row = load_conversation(db, owner.uid, body.continueId)
            if row["status"] not in ("active", "paused") or row["continue_until"] <= now:
                raise problem(409, "not_continuable", "That conversation can no longer be continued. Start fresh.")
            db.execute("UPDATE conversations SET status='active', lease_device=?, lease_until=? WHERE uid=? AND id=?", (device.id, later(seconds=WINDOWS["leaseSeconds"]), owner.uid, row["id"]))
            conversation_id = row["id"]
        else:
            # Starting fresh closes whatever was open, so it is never continued by accident.
            for old in db.execute("SELECT id FROM conversations WHERE uid=? AND status IN ('active','paused')", (owner.uid,)).fetchall():
                db.execute("UPDATE conversations SET status='closed', lease_device=NULL, lease_until=NULL WHERE uid=? AND id=?", (owner.uid, old["id"]))
                mark_extraction(db, owner.uid, old["id"])
            conversation_id = str(uuid4())
            # Conversations held while learning is off are never learned from later.
            db.execute("INSERT INTO conversations (uid,id,status,lease_device,lease_until,started_at,last_turn_at,continue_until,delete_at,extraction) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (owner.uid, conversation_id, "active", device.id, later(seconds=WINDOWS["leaseSeconds"]), now, now, later(minutes=WINDOWS["continueMinutes"]), later(hours=WINDOWS["keepHours"]),
                        "none" if settings(db, owner.uid)["learn"] else "skipped"))
        save_operation(db, owner.uid, str(body.operationId), digest, conversation_id, bool(body.continueId))
        return start_result(db, owner.uid, conversation_id, device.id, bool(body.continueId))

class TurnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seq: int = Field(ge=0, le=10_000_000)
    role: Literal["user", "orbit", "card"]
    text: str = Field(min_length=1, max_length=20_000)

class TurnsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turns: list[TurnIn] = Field(min_length=1, max_length=LIMITS["uploadBatch"])

@conversations.post("/{conversation_id}/turns")
def append(conversation_id: str, body: TurnsBody, owner: Owner, device: CurrentDevice, response: Response):
    """Append turns from the lease-holding device. A retried (device, seq) is stored once (design §5.4)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        housekeeping(db, owner.uid)
        row = load_conversation(db, owner.uid, conversation_id)
        if row["status"] in ("closed", "forgotten"): raise problem(409, "conversation_closed", "This conversation has ended. Start a new one.")
        if row["lease_device"] and row["lease_device"] != device.id:
            raise problem(409, "conversation_moved", device=conversation_view(db, owner.uid, row, device.id)["lastDevice"])
        now, added = stamp(), 0
        for turn in body.turns:
            text = turn.text.strip()[:LIMITS["turnText"]]
            if not text: continue
            cursor = db.execute("INSERT OR IGNORE INTO conversation_turns VALUES (?,?,?,?,?,?,?,?)", (owner.uid, conversation_id, device.id, turn.seq, now, turn.role, seal(text), len(text)))
            added += cursor.rowcount
        # Bounds: drop the oldest turns first.
        while True:
            count, chars = db.execute("SELECT COUNT(*), COALESCE(SUM(chars),0) FROM conversation_turns WHERE uid=? AND conversation_id=?", (owner.uid, conversation_id)).fetchone()
            if count <= LIMITS["conversationTurns"] and chars <= LIMITS["conversationChars"]: break
            oldest = db.execute("SELECT device_id, seq FROM conversation_turns WHERE uid=? AND conversation_id=? ORDER BY at, device_id, seq LIMIT 1", (owner.uid, conversation_id)).fetchone()
            db.execute("DELETE FROM conversation_turns WHERE uid=? AND conversation_id=? AND device_id=? AND seq=?", (owner.uid, conversation_id, oldest["device_id"], oldest["seq"]))
        db.execute("UPDATE conversations SET status='active', lease_device=?, lease_until=?, last_turn_at=?, continue_until=?, delete_at=? WHERE uid=? AND id=?",
                   (device.id, later(seconds=WINDOWS["leaseSeconds"]), now, later(minutes=WINDOWS["continueMinutes"]), later(hours=WINDOWS["keepHours"]), owner.uid, conversation_id))
        fresh = user_turn_count(db, owner.uid, conversation_id) - row["extracted_user_turns"]
        if fresh >= LIMITS["extractEveryUserTurns"]: mark_extraction(db, owner.uid, conversation_id)
        return {"added": added, "conversation": conversation_view(db, owner.uid, load_conversation(db, owner.uid, conversation_id), device.id)}

@conversations.post("/{conversation_id}/pause")
def pause(conversation_id: str, owner: Owner, device: CurrentDevice, response: Response):
    """The voice session ended. The conversation can still be continued within the continue window."""
    private(response)
    with transaction() as db:
        housekeeping(db, owner.uid)
        row = load_conversation(db, owner.uid, conversation_id)
        if row["status"] == "active" and row["lease_device"] in (None, device.id):
            db.execute("UPDATE conversations SET status='paused', lease_device=NULL, lease_until=NULL WHERE uid=? AND id=?", (owner.uid, conversation_id))
            mark_extraction(db, owner.uid, conversation_id)
        return {"conversation": conversation_view(db, owner.uid, load_conversation(db, owner.uid, conversation_id), device.id)}

@conversations.post("/{conversation_id}/close")
def close(conversation_id: str, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        row = load_conversation(db, owner.uid, conversation_id)
        if row["status"] in ("active", "paused"):
            db.execute("UPDATE conversations SET status='closed', lease_device=NULL, lease_until=NULL WHERE uid=? AND id=?", (owner.uid, conversation_id))
            mark_extraction(db, owner.uid, conversation_id)
        return {"conversation": conversation_view(db, owner.uid, load_conversation(db, owner.uid, conversation_id), device.id)}

def forget_rows(db, uid: str, conversation_id: str) -> int:
    """Delete the turns now, and memories learned from them that the user hasn't edited or pinned (design §6.6)."""
    db.execute("DELETE FROM conversation_turns WHERE uid=? AND conversation_id=?", (uid, conversation_id))
    learned = [row["id"] for row in db.execute("SELECT id FROM memories WHERE uid=? AND source_conversation=? AND source_by='learned' AND user_touched=0 AND pinned=0", (uid, conversation_id))]
    for memory_id in learned:
        db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=?", (uid, memory_id))
        db.execute("DELETE FROM memories WHERE uid=? AND id=?", (uid, memory_id))
    db.execute("UPDATE conversations SET status='forgotten', lease_device=NULL, lease_until=NULL, extraction='skipped', claim_id=NULL WHERE uid=? AND id=?", (uid, conversation_id))
    return len(learned)

@conversations.post("/{conversation_id}/forget")
def forget(conversation_id: str, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        load_conversation(db, owner.uid, conversation_id)
        return {"forgotten": True, "learnedRemoved": forget_rows(db, owner.uid, conversation_id)}

@conversations.post("/forget-all")
def forget_all(owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        ids = [row["id"] for row in db.execute("SELECT id FROM conversations WHERE uid=? AND status!='forgotten'", (owner.uid,))]
        removed = sum(forget_rows(db, owner.uid, conversation_id) for conversation_id in ids)
        return {"forgotten": len(ids), "learnedRemoved": removed}

# ----- automatic learning (extraction jobs) ----------------------------------------------------------------------
@conversations.get("/{conversation_id}/peek")
def peek(conversation_id: str, owner: Owner, device: CurrentDevice, response: Response):
    """The last few turns of a continuable conversation, so the continue card can show what it was about. Read-only:
    takes no lease and starts nothing. The text stays on the asking device (hybrid-inference spec, requirement 6.1)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        row = load_conversation(db, owner.uid, conversation_id)
        if row["status"] not in ("active", "paused") or row["continue_until"] <= stamp(): raise problem(409, "not_continuable", "That conversation can no longer be continued.")
        items = [item for item in turns(db, owner.uid, conversation_id, device.id) if item["role"] in ("user", "orbit")][-12:]
        return {"turns": [{"role": item["role"], "text": item["text"][:300]} for item in items]}

@conversations.get("/extraction/next")
def next_extraction(owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        housekeeping(db, owner.uid)
        prefs = settings(db, owner.uid)
        if not available() or not (prefs["enabled"] and prefs["learn"]): return {"conversationId": None}
        now = stamp()
        row = db.execute("SELECT id FROM conversations WHERE uid=? AND status!='forgotten' AND (extraction='pending' OR (extraction='claimed' AND claim_until<=?)) ORDER BY last_turn_at LIMIT 1", (owner.uid, now)).fetchone()
        return {"conversationId": row["id"] if row else None}

@conversations.post("/{conversation_id}/extraction/claim")
def claim(conversation_id: str, owner: Owner, device: CurrentDevice, response: Response):
    """One device at a time runs the extraction (2-minute claim). Returns only the user's own turns (requirement 9.4)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        if not settings(db, owner.uid)["learn"]: raise problem(403, "learning_off", "Learn from conversations is off.")
        row = load_conversation(db, owner.uid, conversation_id)
        now = stamp()
        if not (row["extraction"] == "pending" or (row["extraction"] == "claimed" and (row["claim_until"] or "") <= now)):
            raise problem(409, "not_pending", "Nothing to learn from this conversation right now.")
        claim_id = str(uuid4())
        db.execute("UPDATE conversations SET extraction='claimed', claim_id=?, claim_device=?, claim_until=? WHERE uid=? AND id=?",
                   (claim_id, device.id, later(seconds=WINDOWS["claimSeconds"]), owner.uid, conversation_id))
        said = [item["text"] for item in turns(db, owner.uid, conversation_id) if item["role"] == "user"]
        text, kept = "", []
        for line in reversed(said):
            if len(text) + len(line) + 1 > LIMITS["replayChars"]: break
            kept.append(line); text += line + "\n"
        kept.reverse()
        known = [{"id": item["id"], "text": item["text"]} for item in active_memories(db, owner.uid)]
        return {"claimId": claim_id, "userTurns": kept, "memories": known, "model": CONFIG["extraction"]["model"], "instruction": CONFIG["extraction"]["instruction"],
                "limits": {"facts": LIMITS["learnedPerConversation"], "text": LIMITS["learnedText"]}, "categories": CONFIG["allowedCategories"] + CONFIG["blockedCategories"]}

# ----- long-term memory ------------------------------------------------------------------------------------------
def recent_user_words(db, uid: str, conversation_id: str | None) -> list[str]:
    if not conversation_id: return []
    since = stamp(clock() - timedelta(minutes=LIMITS["provenanceMinutes"]))
    rows = db.execute("SELECT text_enc FROM conversation_turns WHERE uid=? AND conversation_id=? AND role='user' AND at>=?", (uid, conversation_id, since)).fetchall()
    return [unseal(row["text_enc"]) for row in rows]

def check_text(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if not text or len(text) > limit: raise problem(422, "invalid_memory", f"A memory needs 1 to {limit} characters.")
    if guard.sensitive(text): raise problem(422, "sensitive")
    return text

def insert_memory(db, uid, device_id, text, kind, by, status, conversation_id=None, category=None, noticed=True) -> str:
    count = db.execute("SELECT COUNT(*) FROM memories WHERE uid=? AND status IN ('active','suggested')", (uid,)).fetchone()[0]
    if count >= LIMITS["memories"]: raise problem(409, "too_many")
    memory_id, now = str(uuid4()), stamp()
    db.execute("INSERT INTO memories (uid,id,kind,category,text_enc,pinned,source_by,source_device,source_conversation,created_at,updated_at,last_used_at,status,user_touched,noticed) VALUES (?,?,?,?,?,0,?,?,?,?,?,NULL,?,?,?)",
               (uid, memory_id, kind, category, seal(text), by, device_id, conversation_id, now, now, status, int(by == "user"), int(noticed)))
    db.execute("INSERT INTO memory_versions VALUES (?,?,?,?,?,?)", (uid, memory_id, 1, seal(text), by, now))
    return memory_id

def load_memory(db, uid, memory_id):
    row = db.execute("SELECT * FROM memories WHERE uid=? AND id=?", (uid, memory_id)).fetchone()
    if row is None or row["status"] == "forgotten": raise problem(404, "not_found")
    return row

class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: UUID
    text: str = Field(min_length=1, max_length=2000)
    kind: Kind = "fact"
    by: Literal["user", "assistant", "suggest"]
    conversationId: str | None = Field(default=None, max_length=64)

@memory.post("")
def create(body: CreateBody, owner: Owner, device: CurrentDevice, response: Response):
    """`user` comes from Settings. `assistant` saves only if the user just said it (provenance check), otherwise it becomes a suggestion."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        housekeeping(db, owner.uid)
        stored, digest = remembered(db, owner.uid, str(body.operationId), body.model_dump(mode="json"))
        if stored is not None: return {"memory": memory_view(load_memory(db, owner.uid, stored["ref"])), "saved": bool(stored["flag"]), "suggestion": not stored["flag"]}
        text = check_text(body.text, LIMITS["memoryText"])
        if body.by != "user":
            hour = stamp(clock() - timedelta(hours=1))
            writes = db.execute("SELECT COUNT(*) FROM memory_writes WHERE uid=? AND at>=?", (owner.uid, hour)).fetchone()[0]
            if writes >= LIMITS["assistantWritesPerHour"]: raise problem(429, "rate_limited")
            db.execute("INSERT INTO memory_writes VALUES (?,?)", (owner.uid, stamp()))
        if body.by == "assistant" and guard.supported(text, recent_user_words(db, owner.uid, body.conversationId), LIMITS["overlap"]):
            status, by = "active", "assistant"
        elif body.by == "user":
            status, by = "active", "user"
        else:
            status, by = "suggested", "suggest"
            open_ = db.execute("SELECT id FROM memories WHERE uid=? AND status='suggested' ORDER BY created_at, rowid", (owner.uid,)).fetchall()
            for old in open_[: max(0, len(open_) - LIMITS["openSuggestions"] + 1)]:
                db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, old["id"]))
                db.execute("DELETE FROM memories WHERE uid=? AND id=?", (owner.uid, old["id"]))
        memory_id = insert_memory(db, owner.uid, device.id, text, body.kind, by, status, body.conversationId)
        save_operation(db, owner.uid, str(body.operationId), digest, memory_id, status == "active")
        return {"memory": memory_view(load_memory(db, owner.uid, memory_id)), "saved": status == "active", "suggestion": status == "suggested"}

@memory.get("")
def list_memories(owner: Owner, device: CurrentDevice, response: Response, query: str = "", kind: str = "", filter: Literal["", "learned", "suggested"] = ""):
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        housekeeping(db, owner.uid)
        rows = db.execute("SELECT * FROM memories WHERE uid=? AND status IN ('active','suggested') ORDER BY pinned DESC, updated_at DESC, rowid DESC", (owner.uid,)).fetchall()
        items = [memory_view(row) for row in rows]
        if kind: items = [item for item in items if item["kind"] == kind]
        if filter == "learned": items = [item for item in items if item["source"]["by"] == "learned"]
        if filter == "suggested": items = [item for item in items if item["status"] == "suggested"]
        if query.strip(): items = guard.rank(query, items, len(items)) if guard.words(query) else items
        devices = {row["id"]: row["display_name"] for row in db.execute("SELECT id, display_name FROM devices WHERE uid=?", (owner.uid,))}
        for item in items: item["source"]["deviceName"] = devices.get(item["source"]["device"] or "", "a removed device")
        return {"items": items}

class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    kind: Kind | None = None
    pinned: bool | None = None

@memory.post("/delete-all")
def delete_all(owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        count = db.execute("SELECT COUNT(*) FROM memories WHERE uid=?", (owner.uid,)).fetchone()[0]
        db.execute("DELETE FROM memory_versions WHERE uid=?", (owner.uid,))
        db.execute("DELETE FROM memories WHERE uid=?", (owner.uid,))
        return {"deleted": count}

@memory.get("/digest")
def digest(owner: Owner, device: CurrentDevice, response: Response):
    """Pinned first, then most recently used or updated, bounded (design §6.4). Empty when memory is off."""
    private(response)
    with transaction() as db:
        housekeeping(db, owner.uid)
        if not available() or not settings(db, owner.uid)["enabled"]: return {"enabled": False, "text": "", "ids": []}
        items = sorted(active_memories(db, owner.uid), key=lambda item: (item["pinned"], item["lastUsedAt"] or item["updatedAt"]), reverse=True)
        lines, used, ids = [], 0, []
        for item in items[: LIMITS["digestItems"]]:
            line = "- " + item["text"]
            if used + len(line) + 1 > LIMITS["digestChars"]: break
            lines.append(line); used += len(line) + 1; ids.append(item["id"])
        return {"enabled": True, "text": (CONFIG["framing"]["digest"] + "\n" + "\n".join(lines)) if lines else "", "ids": ids}

@memory.get("/search")
def search(owner: Owner, device: CurrentDevice, response: Response, q: Annotated[str, Query(min_length=1, max_length=300)]):
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        found = guard.rank(q, active_memories(db, owner.uid), LIMITS["searchResults"])
        now = stamp()
        for item in found: db.execute("UPDATE memories SET last_used_at=? WHERE uid=? AND id=?", (now, owner.uid, item["id"]))
        return {"items": [{**item, "lastUsedAt": now} for item in found]}

class ForgetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=300)

@memory.post("/forget")
def forget_memory(body: ForgetBody, owner: Owner, device: CurrentDevice, response: Response):
    """The assistant's forget: hides the best match now and purges it after the undo window (requirement 5.6)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        found = guard.rank(body.query, active_memories(db, owner.uid), 1)
        if not found: raise problem(404, "not_found", "Nothing remembered matches that.")
        db.execute("UPDATE memories SET status='forgotten', purge_at=? WHERE uid=? AND id=?", (later(seconds=WINDOWS["undoSeconds"] + 50), owner.uid, found[0]["id"]))
        return {"memory": found[0]}

class LearnedOp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["add", "update"]
    text: str = Field(min_length=1, max_length=1000)
    kind: Kind = "fact"
    category: str = Field(default="fact", max_length=40)
    evidence: str = Field(min_length=1, max_length=1000)
    id: str | None = Field(default=None, max_length=64)

class LearnedInference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["on_device", "in_cloud"]
    model: str = Field(default="", max_length=80)
class LearnedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversationId: str = Field(max_length=64)
    claimId: str = Field(max_length=64)
    # Where the client's model ran. Recorded for transparency only: every check below is the same for both sources.
    inference: LearnedInference | None = None
    operations: list[LearnedOp] = Field(default_factory=list, max_length=20)

@memory.post("/learned")
def learned(body: LearnedBody, owner: Owner, device: CurrentDevice, response: Response):
    """The extraction result. The server, not the model, decides what is saved (design §6.6, requirements 9.5–9.8)."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        if not settings(db, owner.uid)["learn"]: raise problem(403, "learning_off", "Learn from conversations is off.")
        row = load_conversation(db, owner.uid, body.conversationId)
        if row["extraction"] != "claimed" or row["claim_id"] != body.claimId or row["claim_device"] != device.id or (row["claim_until"] or "") <= stamp():
            raise problem(409, "stale_claim", "This learning job was taken over or expired.")
        said = [item["text"] for item in turns(db, owner.uid, body.conversationId) if item["role"] == "user"]
        day = stamp(clock() - timedelta(days=1))
        today = db.execute("SELECT COUNT(*) FROM memory_versions WHERE uid=? AND changed_by='learned' AND changed_at>=?", (owner.uid, day)).fetchone()[0]
        saved, dropped = [], 0
        for op in body.operations:
            text = " ".join(op.text.split())
            ok = (len(saved) < LIMITS["learnedPerConversation"] and today + len(saved) < LIMITS["learnedPerDay"] and 0 < len(text) <= LIMITS["learnedText"]
                  and guard.quoted(op.evidence, said) and guard.overlap(text, op.evidence) >= LIMITS["learnedOverlap"] and guard.anchored(text, op.evidence)
                  and not guard.blocked(text + " " + op.evidence, op.category, CONFIG["blockedCategories"]))
            if ok and op.op == "update":
                target = db.execute("SELECT * FROM memories WHERE uid=? AND id=? AND status='active'", (owner.uid, op.id or "")).fetchone()
                ok = target is not None and target["source_by"] == "learned" and not target["user_touched"] and not target["pinned"]
            if ok and any(guard.overlap(text, item["text"]) >= 0.9 and guard.overlap(item["text"], text) >= 0.9 for item in active_memories(db, owner.uid)):
                ok = False  # already known
            if not ok:
                dropped += 1; continue
            now = stamp()
            if op.op == "update":
                version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, op.id)).fetchone()[0]
                db.execute("INSERT INTO memory_versions VALUES (?,?,?,?,?,?)", (owner.uid, op.id, version, seal(text), "learned", now))
                db.execute("UPDATE memories SET text_enc=?, kind=?, category=?, updated_at=?, source_conversation=?, noticed=0, source_inference=? WHERE uid=? AND id=?", (seal(text), op.kind, op.category, now, body.conversationId, body.inference.source if body.inference else None, owner.uid, op.id))
                saved.append(memory_view(load_memory(db, owner.uid, op.id)))
            else:
                try: memory_id = insert_memory(db, owner.uid, device.id, text, op.kind, "learned", "active", body.conversationId, op.category, noticed=False)
                except Exception: dropped += 1; continue
                db.execute("UPDATE memory_versions SET changed_by='learned' WHERE uid=? AND memory_id=?", (owner.uid, memory_id))
                if body.inference: db.execute("UPDATE memories SET source_inference=? WHERE uid=? AND id=?", (body.inference.source, owner.uid, memory_id))
                saved.append(memory_view(load_memory(db, owner.uid, memory_id)))
        db.execute("UPDATE conversations SET extraction='done', claim_id=NULL, claim_device=NULL, claim_until=NULL, extracted_user_turns=? WHERE uid=? AND id=?",
                   (user_turn_count(db, owner.uid, body.conversationId), owner.uid, body.conversationId))
        return {"saved": saved, "dropped": dropped}

@memory.get("/learned/notice")
def learned_notice(owner: Owner, device: CurrentDevice, response: Response):
    """Learned memories the user hasn't been shown yet, for the 'Orbit learned…' card (requirement 9.9)."""
    private(response)
    with transaction() as db:
        if not available() or not settings(db, owner.uid)["enabled"]: return {"items": []}
        rows = db.execute("SELECT * FROM memories WHERE uid=? AND status='active' AND noticed=0 ORDER BY updated_at", (owner.uid,)).fetchall()
        return {"items": [memory_view(row) for row in rows]}

class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    via: Via = "card"  # how the user decided: the card button, or their own spoken or typed answer
class AckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(max_length=100)

@memory.post("/learned/notice")
def acknowledge(body: AckBody, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        for memory_id in body.ids: db.execute("UPDATE memories SET noticed=1 WHERE uid=? AND id=?", (owner.uid, memory_id))
        return {"acknowledged": len(body.ids)}

@memory.post("/{memory_id}")
def edit(memory_id: str, body: EditBody, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        row = load_memory(db, owner.uid, memory_id)
        now = stamp()
        if body.text is not None:
            text = check_text(body.text, LIMITS["memoryText"])
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, memory_id)).fetchone()[0]
            db.execute("INSERT INTO memory_versions VALUES (?,?,?,?,?,?)", (owner.uid, memory_id, version, seal(text), "user", now))
            db.execute("UPDATE memories SET text_enc=? WHERE uid=? AND id=?", (seal(text), owner.uid, memory_id))
        if body.kind is not None: db.execute("UPDATE memories SET kind=? WHERE uid=? AND id=?", (body.kind, owner.uid, memory_id))
        if body.pinned is not None: db.execute("UPDATE memories SET pinned=? WHERE uid=? AND id=?", (int(body.pinned), owner.uid, memory_id))
        db.execute("UPDATE memories SET user_touched=1, updated_at=? WHERE uid=? AND id=?", (now, owner.uid, memory_id))
        return {"memory": memory_view(load_memory(db, owner.uid, row["id"]))}

@memory.post("/{memory_id}/delete")
def delete(memory_id: str, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    with transaction() as db:
        load_memory(db, owner.uid, memory_id)
        db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, memory_id))
        db.execute("DELETE FROM memories WHERE uid=? AND id=?", (owner.uid, memory_id))
        return {"deleted": True}

@memory.post("/{memory_id}/confirm")
def confirm(memory_id: str, owner: Owner, device: CurrentDevice, response: Response, body: DecisionBody | None = None):
    """The Save button on a suggestion card. UI only: the memory tool has no confirm operation."""
    private(response)
    with transaction() as db:
        require_on(db, owner.uid)
        row = load_memory(db, owner.uid, memory_id)
        if row["status"] != "suggested": raise problem(409, "not_suggestion", "That memory is already saved.")
        db.execute("UPDATE memories SET status='active', source_by='confirmed', user_touched=1, confirmed_via=?, updated_at=? WHERE uid=? AND id=?", (body.via if body else "card", stamp(), owner.uid, memory_id))
        return {"memory": memory_view(load_memory(db, owner.uid, memory_id))}

@memory.post("/{memory_id}/dismiss")
def dismiss(memory_id: str, owner: Owner, device: CurrentDevice, response: Response, body: DecisionBody | None = None):
    private(response)
    with transaction() as db:
        row = load_memory(db, owner.uid, memory_id)
        if row["status"] != "suggested": raise problem(409, "not_suggestion", "That memory is already saved.")
        db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, memory_id))
        db.execute("DELETE FROM memories WHERE uid=? AND id=?", (owner.uid, memory_id))
        return {"dismissed": True}

@memory.post("/{memory_id}/undo")
def undo(memory_id: str, owner: Owner, device: CurrentDevice, response: Response):
    """Undo the latest change: restore a voice-forgotten memory, restore the previous text of an update, or remove a new save."""
    private(response)
    with transaction() as db:
        row = db.execute("SELECT * FROM memories WHERE uid=? AND id=?", (owner.uid, memory_id)).fetchone()
        if row is None: raise problem(404, "not_found")
        if row["status"] == "forgotten":
            db.execute("UPDATE memories SET status='active', purge_at=NULL WHERE uid=? AND id=?", (owner.uid, memory_id))
            return {"memory": memory_view(load_memory(db, owner.uid, memory_id)), "restored": True}
        versions = db.execute("SELECT * FROM memory_versions WHERE uid=? AND memory_id=? ORDER BY version DESC", (owner.uid, memory_id)).fetchall()
        if len(versions) >= 2:
            db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=? AND version=?", (owner.uid, memory_id, versions[0]["version"]))
            db.execute("UPDATE memories SET text_enc=?, updated_at=?, noticed=1 WHERE uid=? AND id=?", (versions[1]["text_enc"], stamp(), owner.uid, memory_id))
            return {"memory": memory_view(load_memory(db, owner.uid, memory_id)), "restored": True}
        db.execute("DELETE FROM memory_versions WHERE uid=? AND memory_id=?", (owner.uid, memory_id))
        db.execute("DELETE FROM memories WHERE uid=? AND id=?", (owner.uid, memory_id))
        return {"memory": None, "removed": True}
