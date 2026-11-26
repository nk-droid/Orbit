from contextlib import contextmanager
import json
import re
import time
from orbit.reminders import database as base_database
from .config import WorkspaceError, unseal

@contextmanager
def database():
    with base_database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS google_connections (
            uid TEXT NOT NULL, id TEXT NOT NULL, subject TEXT NOT NULL, email TEXT NOT NULL, label TEXT NOT NULL,
            scopes TEXT NOT NULL, services TEXT NOT NULL, tokens TEXT, revision INTEGER NOT NULL, status TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(uid,id), UNIQUE(uid,subject));
        CREATE TABLE IF NOT EXISTS google_oauth_states (
            digest TEXT PRIMARY KEY, uid TEXT NOT NULL, payload TEXT NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS workspace_actions (
            uid TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
            connection_id TEXT NOT NULL, connection_revision INTEGER NOT NULL, service TEXT NOT NULL, tool TEXT NOT NULL,
            payload TEXT NOT NULL, schema_hash TEXT NOT NULL, digest TEXT NOT NULL, read_only INTEGER NOT NULL,
            status TEXT NOT NULL, result TEXT, confirmation TEXT, process_id TEXT,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL,
            PRIMARY KEY(uid,id), UNIQUE(uid,operation_id));
        CREATE TABLE IF NOT EXISTS google_disclosures (uid TEXT PRIMARY KEY, version TEXT NOT NULL, accepted_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_conversations (uid TEXT NOT NULL, connection_id TEXT NOT NULL, conversation_id TEXT NOT NULL, name TEXT NOT NULL, seen_at REAL NOT NULL, PRIMARY KEY(uid,connection_id,conversation_id));
        CREATE INDEX IF NOT EXISTS workspace_actions_owner ON workspace_actions(uid,status,created_at);
        ''')
        # Read payloads/results are short-lived coordination data, not full history.
        db.execute("DELETE FROM google_oauth_states WHERE expires_at<?", (time.time(),))
        db.execute("DELETE FROM chat_conversations WHERE seen_at<?", (time.time()-86400,))
        db.execute("DELETE FROM workspace_actions WHERE read_only=1 AND updated_at<?", (time.time()-86400,))
        yield db

def connection(uid, identifier):
    with database() as db:
        row = db.execute("SELECT * FROM google_connections WHERE uid=? AND id=? AND status='connected'", (uid, identifier)).fetchone()
    if row is None: raise WorkspaceError("connection_missing", "That Google account is disconnected or unavailable.", 404)
    return row

def public_connection(row):
    return {"id": row["id"], "email": row["email"], "label": row["label"], "services": json.loads(row["services"]), "status": row["status"], "revision": row["revision"]}

def connections(uid):
    with database() as db: rows = db.execute("SELECT * FROM google_connections WHERE uid=? AND status='connected' ORDER BY created_at", (uid,)).fetchall()
    return [public_connection(row) for row in rows]

def _named(uid, identifier):
    """The model often names the account ("me@school.edu", "Work", "school.edu") instead of passing its connectionId.
    Accept that only when exactly one of this user's connected accounts matches; never guess between several."""
    wanted = identifier.strip().lower()
    rows = connections(uid)
    for key in (lambda r: r["email"].lower(), lambda r: (r.get("label") or "").lower(), lambda r: r["email"].lower().rsplit("@", 1)[-1]):
        found = [r for r in rows if key(r) == wanted]
        if len(found) == 1: return connection(uid, found[0]["id"])
        if len(found) > 1: raise WorkspaceError("account_selection_required", f"Several connected Google accounts match {identifier!r}. Ask the user which one and pass its connectionId.", 409)
    raise WorkspaceError("account_selection_required", f"No connected Google account matches {identifier!r}. Use operation=connections and pass the connectionId of the account the user named.", 409)
def resolve_connection(uid, service, identifier=None):
    if identifier:
        # A connection ID (a UUID) is looked up strictly; anything else may be the account's name, label or domain.
        row = connection(uid, identifier) if re.fullmatch(r"[0-9a-fA-F-]{32,36}", identifier.strip()) else _named(uid, identifier)
    else:
        rows = [row for row in connections(uid) if service in row["services"]]
        if not rows: raise WorkspaceError("account_selection_required", "Connect a Google account for this service first.", 409)
        if len(rows) > 1:
            listed = "; ".join(f"{r['email']} ({r['label']}): connectionId {r['id']}" for r in rows)
            raise WorkspaceError("account_selection_required", f"Several Google accounts are connected: {listed}. If the user named one, call again with its connectionId; otherwise ask which one.", 409)
        row = connection(uid, rows[0]["id"])
    if service not in json.loads(row["services"]): raise WorkspaceError("scope_required", "Reconnect this Google account and grant access to the requested service.", 403)
    return row

def disclosure_accepted(uid, version):
    with database() as db: row = db.execute("SELECT version FROM google_disclosures WHERE uid=?", (uid,)).fetchone()
    return bool(row and row["version"] == version)
def action(uid, identifier):
    with database() as db: row = db.execute("SELECT * FROM workspace_actions WHERE uid=? AND id=?", (uid, identifier)).fetchone()
    if row is None: raise WorkspaceError("action_missing", "That Google task is unavailable.", 404)
    return row

def public_action(row):
    payload = unseal(row["payload"])
    with database() as db: account = db.execute("SELECT email,label FROM google_connections WHERE uid=? AND id=?", (row["uid"],row["connection_id"])).fetchone()
    return {"id": row["id"], "connectionId": row["connection_id"], "account": account["email"] if account else "Disconnected account",
            "label": account["label"] if account else "Disconnected account", "service": row["service"], "tool": row["tool"],
            "arguments": payload["arguments"], "preview": {key:value for key,value in payload.items() if key != "arguments" and not key.startswith("_") and key not in ("approvedVia","decidedVia")}, "approvedVia": payload.get("approvedVia"), "decidedVia": payload.get("decidedVia"), "digest": row["digest"], "readOnly": bool(row["read_only"]), "status": row["status"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"],
            "result": unseal(row["result"]) if row["result"] else None,
            "confirmation": unseal(row["confirmation"]) if row["confirmation"] else None}
