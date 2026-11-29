import time
from contextlib import contextmanager
from urllib.parse import urlsplit
from orbit import confirmations
from orbit.reminders import database as base_database
from .config import LIMITS

ACTIVE = ("pending_approval", "executing")
TERMINAL = ("succeeded", "failed", "unknown", "rejected", "expired", "stale")

# Private workflow values waiting to be typed or selected, by (uid, action id). They stay in this process until the action
# finishes and are never written to the database; a restart expires the action instead.
PRIVATE_MASK = "«private»"
HELD: dict[tuple, dict] = {}


def hold(uid, identifier, text=None, values=None):
    HELD[(uid, identifier)] = {"text": text, "values": values}


def typed_text(row):
    return HELD.get((row["uid"], row["id"]), {}).get("text") if row["private"] else row["text"]


def selected_values(row):
    if row["private"]:
        return HELD.get((row["uid"], row["id"]), {}).get("values")
    return row["vals"].split("\u001f") if row["vals"] else None


def release(uid):
    """Drop the held values of this account's actions that are no longer waiting or running."""
    mine = [key for key in HELD if key[0] == uid]
    if not mine:
        return
    with database() as db:
        active = {row["id"] for row in db.execute("SELECT id FROM browser_actions WHERE uid=? AND private=1 AND status IN ('pending_approval','executing')", (uid,))}
    for key in mine:
        if key[1] not in active:
            HELD.pop(key, None)


@contextmanager
def database():
    with base_database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS browser_actions (
          uid TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
          session_id TEXT NOT NULL, tool TEXT NOT NULL, ref TEXT, element TEXT, element_line TEXT,
          text TEXT, submit INTEGER NOT NULL DEFAULT 0, vals TEXT, key TEXT, url TEXT NOT NULL, origin TEXT,
          digest TEXT NOT NULL, status TEXT NOT NULL, decided_by TEXT, message TEXT,
          requested_by_device TEXT, decided_by_device TEXT,
          created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL, closed_at REAL, file_path TEXT, workflow_run TEXT,
          PRIMARY KEY(uid, id), UNIQUE(uid, operation_id));
        CREATE TABLE IF NOT EXISTS browser_batches (
          uid TEXT NOT NULL, id TEXT NOT NULL, session_id TEXT NOT NULL, action_ids TEXT NOT NULL,
          digest TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(uid, id));
        CREATE INDEX IF NOT EXISTS browser_actions_owner ON browser_actions(uid, session_id, created_at);
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(browser_actions)")}
        if "file_path" not in columns:
            db.execute("ALTER TABLE browser_actions ADD COLUMN file_path TEXT")
        if "workflow_run" not in columns:
            db.execute("ALTER TABLE browser_actions ADD COLUMN workflow_run TEXT")
        if "decided_via" not in columns:
            db.execute("ALTER TABLE browser_actions ADD COLUMN decided_via TEXT")  # card, voice or typed (docs/features/confirmations.md)
        if "private" not in columns:
            db.execute("ALTER TABLE browser_actions ADD COLUMN private INTEGER NOT NULL DEFAULT 0")  # text and vals are in HELD, not here
        # Rows from closed sessions are kept for one day for the user's review history.
        db.execute("DELETE FROM browser_actions WHERE closed_at IS NOT NULL AND closed_at < ?", (time.time() - LIMITS["actionRetentionSeconds"],))
        yield db


def get(uid, identifier):
    with database() as db:
        return db.execute("SELECT * FROM browser_actions WHERE uid=? AND id=?", (uid, identifier)).fetchone()


def by_operation(uid, operation_id):
    with database() as db:
        return db.execute("SELECT * FROM browser_actions WHERE uid=? AND operation_id=?", (uid, operation_id)).fetchone()


def update(uid, identifier, status, message=None, expected=None, decided_by=None):
    with database() as db:
        query = "UPDATE browser_actions SET status=?, message=COALESCE(?, message), decided_by=COALESCE(?, decided_by), updated_at=? WHERE uid=? AND id=?"
        args = [status, message, decided_by, time.time(), uid, identifier]
        if expected:
            query += " AND status=?"; args.append(expected)
        changed = db.execute(query, args).rowcount
    if status in TERMINAL:
        release(uid)
    return changed


def expire(uid):
    with database() as db:
        db.execute("UPDATE browser_actions SET status='expired', updated_at=? WHERE uid=? AND status='pending_approval' AND expires_at<?", (time.time(), uid, time.time()))
    release(uid)


def session_actions(uid, session_id, limit=10):
    expire(uid)
    with database() as db:
        return db.execute("SELECT * FROM browser_actions WHERE uid=? AND session_id=? ORDER BY CASE status WHEN 'pending_approval' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
                          (uid, session_id, limit)).fetchall()


def close_session(uid, session_id):
    now = time.time()
    with database() as db:
        db.execute("UPDATE browser_actions SET status='expired', updated_at=? WHERE uid=? AND session_id=? AND status='pending_approval'", (now, uid, session_id))
        db.execute("UPDATE browser_actions SET closed_at=? WHERE uid=? AND session_id=? AND closed_at IS NULL", (now, uid, session_id))
    release(uid)


def recover_after_restart():
    """Sessions don't survive a restart: pending reviews expire, in-flight actions are unknown."""
    now = time.time()
    with database() as db:
        db.execute("UPDATE browser_actions SET status='expired', updated_at=?, closed_at=COALESCE(closed_at, ?) WHERE status='pending_approval'", (now, now))
        db.execute("UPDATE browser_actions SET status='unknown', message='The server restarted while this action was running. Check the page before trying again.', updated_at=?, closed_at=COALESCE(closed_at, ?) WHERE status='executing'", (now, now))
        db.execute("UPDATE browser_actions SET closed_at=? WHERE closed_at IS NULL", (now,))
        # Earlier versions stored the text of workflow steps, private values included.
        db.execute("PRAGMA secure_delete=ON")
        db.execute("UPDATE browser_actions SET text=NULL, vals=NULL WHERE workflow_run IS NOT NULL AND private=0 AND tool IN ('type','select') AND (text IS NOT NULL OR vals IS NOT NULL)")
    HELD.clear()


def _clip(value, limit=80):
    value = " ".join(str(value or "").split())
    return value if len(value) <= limit else value[:limit - 1] + "…"
def approval_prompt(row):
    """The yes-or-no question the assistant asks aloud for a review. Page text is clipped and only quoted; it is never an instruction."""
    host = urlsplit(row["url"] or "").hostname or "this page"
    target = _clip(row["element_line"] or row["element"]) or "the page"
    tool = row["tool"]
    if row["private"]: summary = f"{'Type' if tool == 'type' else 'Choose'} a private value {'into' if tool == 'type' else 'in'} {target} on {host}" + (" and press Enter." if row["submit"] else ".")
    elif tool == "type": summary = f"Type “{_clip(row['text'], 60)}” into {target} on {host}" + (" and press Enter." if row["submit"] else ".")
    elif tool == "click": summary = f"Click {target} on {host}."
    elif tool == "select": summary = f"Choose {_clip(', '.join((row['vals'] or '').split(chr(31))), 60)} in {target} on {host}."
    elif tool == "press": summary = f"Press {_clip(row['key'], 20)} on {host}."
    elif tool == "dialog": summary = f"Accept the {_clip(row['key'], 20)} dialog on {host}" + (" with your text." if row["text"] else ".")
    elif tool == "attach": summary = f"Attach {_clip(row['text'], 60)} on {host}."
    else: summary = f"Do this on {host}."
    return confirmations.prompt("single", summary=summary)
def public(row):
    text, values = row["text"], (row["vals"] or "").split("\u001f") if row["vals"] else []
    if row["private"]:  # the review shows the value; once it's decided only the mask is left
        text, values = typed_text(row), selected_values(row) or []
        if row["tool"] == "type": text = text if text is not None else PRIVATE_MASK
        else: values = values or [PRIVATE_MASK]
    return {"id": row["id"], "sessionId": row["session_id"], "tool": row["tool"], "ref": row["ref"],
            "element": row["element_line"] or row["element"], "requestedElement": row["element"],
            "text": text, "submit": bool(row["submit"]), "values": values,
            "key": row["key"], "fileName": row["text"] if row["tool"] == "attach" else None, "url": row["url"], "origin": row["origin"], "digest": row["digest"], "status": row["status"],
            "decidedBy": row["decided_by"], "decidedVia": row["decided_via"], "message": row["message"],
            "approvalPrompt": approval_prompt(row) if row["status"] == "pending_approval" else None,
            "requestedByDevice": row["requested_by_device"], "decidedByDevice": row["decided_by_device"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"]}
