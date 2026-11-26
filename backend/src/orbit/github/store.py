"""GitHub tables (spec §6.1): one connection per (Orbit account, GitHub user), OAuth states, the private-read guard, review actions."""
from contextlib import contextmanager
import time
from orbit.reminders import database as base_database
from .config import POLICY, GitHubError, unseal
@contextmanager
def database():
    with base_database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS github_connections (
            uid TEXT NOT NULL, id TEXT NOT NULL, github_user_id TEXT NOT NULL, login TEXT NOT NULL, label TEXT NOT NULL, tokens TEXT,
            token_expires_at REAL, read_only INTEGER NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(uid,id), UNIQUE(uid,github_user_id));
        CREATE TABLE IF NOT EXISTS github_oauth_states (digest TEXT PRIMARY KEY, uid TEXT NOT NULL, payload TEXT NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS github_disclosures (uid TEXT PRIMARY KEY, version TEXT NOT NULL, accepted_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS github_private_reads (uid TEXT NOT NULL, repo TEXT NOT NULL, visibility TEXT NOT NULL, read_at REAL NOT NULL, PRIMARY KEY(uid,repo));
        CREATE TABLE IF NOT EXISTS github_actions (
            uid TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
            connection_id TEXT NOT NULL, connection_revision INTEGER NOT NULL, tool TEXT NOT NULL, intent TEXT, repo TEXT,
            payload TEXT NOT NULL, schema_hash TEXT NOT NULL, digest TEXT NOT NULL, tier TEXT NOT NULL,
            status TEXT NOT NULL, result TEXT, process_id TEXT,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL, started_at REAL,
            PRIMARY KEY(uid,id), UNIQUE(uid,operation_id));
        CREATE INDEX IF NOT EXISTS github_actions_owner ON github_actions(uid,status,created_at);
        ''')
        now = time.time()
        db.execute("DELETE FROM github_oauth_states WHERE expires_at<?", (now,))
        db.execute("DELETE FROM github_actions WHERE tier='read' AND updated_at<?", (now - 86400,))  # read results are purged after 24 hours
        db.execute("DELETE FROM github_private_reads WHERE read_at<?", (now - POLICY["guard"]["windowSeconds"],))
        yield db
def connection(uid, identifier, any_status=False):
    with database() as db:
        row = db.execute("SELECT * FROM github_connections WHERE uid=? AND id=?" + ("" if any_status else " AND status='connected'"), (uid, identifier)).fetchone()
    if row is None: raise GitHubError("connection_missing", "That GitHub account is disconnected or unavailable.", 404)
    return row
def public_connection(row, installations=None):
    value = {"id": row["id"], "login": row["login"], "label": row["label"], "readOnly": bool(row["read_only"]), "status": row["status"], "revision": row["revision"]}
    if installations is not None: value["installations"] = installations
    return value
def connections(uid):
    with database() as db:
        rows = db.execute("SELECT * FROM github_connections WHERE uid=? AND status IN ('connected','reconnect_required') ORDER BY created_at", (uid,)).fetchall()
    return rows
def resolve_connection(uid, identifier=None):
    if identifier:
        row = connection(uid, identifier, any_status=True)
        if row["status"] == "reconnect_required": raise GitHubError("reconnect_required", "Reconnect this GitHub account on the GitHub accounts card.", 401)
        if row["status"] != "connected": raise GitHubError("connection_missing", "That GitHub account is disconnected or unavailable.", 404)
        return row
    rows = [row for row in connections(uid) if row["status"] == "connected"]
    if len(rows) != 1:
        raise GitHubError("account_selection_required", "Choose which connected GitHub account to use." if rows else "Connect a GitHub account first.", 409)
    return rows[0]
def disclosure_accepted(uid, version):
    with database() as db: row = db.execute("SELECT version FROM github_disclosures WHERE uid=?", (uid,)).fetchone()
    return bool(row and row["version"] == version)
def action(uid, identifier):
    with database() as db: row = db.execute("SELECT * FROM github_actions WHERE uid=? AND id=?", (uid, identifier)).fetchone()
    if row is None: raise GitHubError("action_missing", "That GitHub task is unavailable.", 404)
    return row
def public_action(row):
    payload = unseal(row["payload"])
    with database() as db:
        account = db.execute("SELECT login,label FROM github_connections WHERE uid=? AND id=?", (row["uid"], row["connection_id"])).fetchone()
    preview = payload.get("preview", {})
    return {"id": row["id"], "connectionId": row["connection_id"], "account": account["login"] if account else "Disconnected account",
            "label": account["label"] if account else "Disconnected account", "tool": row["tool"], "intent": row["intent"], "repo": row["repo"], "tier": row["tier"],
            "arguments": payload["arguments"], "preview": preview, "digest": row["digest"], "readOnly": row["tier"] == "read",
            "requiresTypedConfirmation": row["tier"] == "high", "confirmationText": preview.get("confirmationText") if row["tier"] == "high" else None,
            "approvalPrompt": preview.get("approvalPrompt"), "approvedVia": payload.get("approvedVia"), "decidedVia": payload.get("decidedVia"),
            "status": row["status"], "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"],
            "result": unseal(row["result"]) if row["result"] else None}
