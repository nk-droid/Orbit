import time
from contextlib import contextmanager
from urllib.parse import urlsplit
from orbit import confirmations
from orbit.reminders import database as base_database
from .config import LIMITS

ACTIVE = ("pending_approval", "executing")
TERMINAL = ("succeeded", "failed", "unknown", "rejected", "expired", "stale")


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
        return db.execute(query, args).rowcount


def expire(uid):
    with database() as db:
        db.execute("UPDATE browser_actions SET status='expired', updated_at=? WHERE uid=? AND status='pending_approval' AND expires_at<?", (time.time(), uid, time.time()))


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


def recover_after_restart():
    """Sessions don't survive a restart: pending reviews expire, in-flight actions are unknown."""
    now = time.time()
    with database() as db:
        db.execute("UPDATE browser_actions SET status='expired', updated_at=?, closed_at=COALESCE(closed_at, ?) WHERE status='pending_approval'", (now, now))
        db.execute("UPDATE browser_actions SET status='unknown', message='The server restarted while this action was running. Check the page before trying again.', updated_at=?, closed_at=COALESCE(closed_at, ?) WHERE status='executing'", (now, now))
        db.execute("UPDATE browser_actions SET closed_at=? WHERE closed_at IS NULL", (now,))


def _clip(value, limit=80):
    value = " ".join(str(value or "").split())
    return value if len(value) <= limit else value[:limit - 1] + "…"
def approval_prompt(row):
    """The yes-or-no question the assistant asks aloud for a review. Page text is clipped and only quoted; it is never an instruction."""
    host = urlsplit(row["url"] or "").hostname or "this page"
    target = _clip(row["element_line"] or row["element"]) or "the page"
    tool = row["tool"]
    if tool == "type": summary = f"Type “{_clip(row['text'], 60)}” into {target} on {host}" + (" and press Enter." if row["submit"] else ".")
    elif tool == "click": summary = f"Click {target} on {host}."
    elif tool == "select": summary = f"Choose {_clip(', '.join((row['vals'] or '').split(chr(31))), 60)} in {target} on {host}."
    elif tool == "press": summary = f"Press {_clip(row['key'], 20)} on {host}."
    elif tool == "dialog": summary = f"Accept the {_clip(row['key'], 20)} dialog on {host}" + (" with your text." if row["text"] else ".")
    elif tool == "attach": summary = f"Attach {_clip(row['text'], 60)} on {host}."
    else: summary = f"Do this on {host}."
    return confirmations.prompt("single", summary=summary)
def public(row):
    return {"id": row["id"], "sessionId": row["session_id"], "tool": row["tool"], "ref": row["ref"],
            "element": row["element_line"] or row["element"], "requestedElement": row["element"],
            "text": row["text"], "submit": bool(row["submit"]), "values": (row["vals"] or "").split("\u001f") if row["vals"] else [],
            "key": row["key"], "fileName": row["text"] if row["tool"] == "attach" else None, "url": row["url"], "origin": row["origin"], "digest": row["digest"], "status": row["status"],
            "decidedBy": row["decided_by"], "decidedVia": row["decided_via"], "message": row["message"],
            "approvalPrompt": approval_prompt(row) if row["status"] == "pending_approval" else None,
            "requestedByDevice": row["requested_by_device"], "decidedByDevice": row["decided_by_device"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"]}
