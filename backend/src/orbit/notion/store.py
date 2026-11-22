"""Notion tables (spec §6.1): one client registration per issuer, one connection per (workspace, Notion user), review actions."""
from contextlib import contextmanager
import time
from orbit.reminders import database as base_database
from .config import NotionError, unseal
@contextmanager
def database():
    with base_database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS notion_clients (
            issuer TEXT PRIMARY KEY, client_id TEXT NOT NULL, registration TEXT NOT NULL, redirect_uri TEXT NOT NULL, registered_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS notion_connections (
            uid TEXT NOT NULL, id TEXT NOT NULL, issuer TEXT NOT NULL, client_id TEXT NOT NULL, notion_user_id TEXT NOT NULL, workspace_id TEXT NOT NULL,
            workspace_name TEXT NOT NULL, user_name TEXT NOT NULL, user_type TEXT NOT NULL, label TEXT NOT NULL, tokens TEXT,
            token_expires_at REAL NOT NULL, read_only INTEGER NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY(uid,id), UNIQUE(uid,workspace_id,notion_user_id));
        CREATE TABLE IF NOT EXISTS notion_oauth_states (digest TEXT PRIMARY KEY, uid TEXT NOT NULL, payload TEXT NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS notion_disclosures (uid TEXT PRIMARY KEY, version TEXT NOT NULL, accepted_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS notion_private_reads (uid TEXT PRIMARY KEY, read_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS notion_actions (
            uid TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
            connection_id TEXT NOT NULL, connection_revision INTEGER NOT NULL, tool TEXT NOT NULL, intent TEXT,
            payload TEXT NOT NULL, schema_hash TEXT NOT NULL, digest TEXT NOT NULL, tier TEXT NOT NULL,
            status TEXT NOT NULL, result TEXT, process_id TEXT,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL NOT NULL, started_at REAL,
            PRIMARY KEY(uid,id), UNIQUE(uid,operation_id));
        CREATE INDEX IF NOT EXISTS notion_actions_owner ON notion_actions(uid,status,created_at);
        ''')
        now = time.time()
        db.execute("DELETE FROM notion_oauth_states WHERE expires_at<?", (now,))
        db.execute("DELETE FROM notion_actions WHERE tier='read' AND updated_at<?", (now - 86400,))
        db.execute("DELETE FROM notion_private_reads WHERE read_at<?", (now - 86400,))
        yield db
def connection(uid, identifier, any_status=False):
    with database() as db:
        row = db.execute("SELECT * FROM notion_connections WHERE uid=? AND id=?" + ("" if any_status else " AND status='connected'"), (uid, identifier)).fetchone()
    if row is None: raise NotionError("connection_missing", "That Notion workspace is disconnected or unavailable.", 404)
    return row
def public_connection(row):
    return {"id": row["id"], "workspaceId": row["workspace_id"], "workspaceName": row["workspace_name"], "userName": row["user_name"], "userType": row["user_type"],
            "label": row["label"], "readOnly": bool(row["read_only"]), "status": row["status"], "revision": row["revision"]}
def connections(uid):
    with database() as db:
        rows = db.execute("SELECT * FROM notion_connections WHERE uid=? AND status IN ('connected','reconnect_required') ORDER BY created_at", (uid,)).fetchall()
    return [public_connection(row) for row in rows]
def resolve_connection(uid, identifier=None):
    if identifier:
        row = connection(uid, identifier, any_status=True)
        if row["status"] == "reconnect_required": raise NotionError("reconnect_required", "Reconnect this Notion workspace on the Notion workspaces card.", 401)
        if row["status"] != "connected": raise NotionError("connection_missing", "That Notion workspace is disconnected or unavailable.", 404)
        return row
    rows = [row for row in connections(uid) if row["status"] == "connected"]
    if len(rows) != 1:
        raise NotionError("account_selection_required", "Choose which connected Notion workspace to use." if rows else "Connect a Notion workspace first.", 409)
    return connection(uid, rows[0]["id"])
def disclosure_accepted(uid, version):
    with database() as db: row = db.execute("SELECT version FROM notion_disclosures WHERE uid=?", (uid,)).fetchone()
    return bool(row and row["version"] == version)
def action(uid, identifier):
    with database() as db: row = db.execute("SELECT * FROM notion_actions WHERE uid=? AND id=?", (uid, identifier)).fetchone()
    if row is None: raise NotionError("action_missing", "That Notion task is unavailable.", 404)
    return row
def public_action(row):
    payload = unseal(row["payload"])
    with database() as db:
        account = db.execute("SELECT workspace_name,label FROM notion_connections WHERE uid=? AND id=?", (row["uid"], row["connection_id"])).fetchone()
    return {"id": row["id"], "connectionId": row["connection_id"], "workspace": account["workspace_name"] if account else "Disconnected workspace",
            "label": account["label"] if account else "Disconnected workspace", "tool": row["tool"], "intent": row["intent"], "tier": row["tier"],
            "arguments": payload["arguments"], "preview": payload.get("preview", {}), "digest": row["digest"], "readOnly": row["tier"] == "read",
            "requiresTypedConfirmation": row["tier"] == "high", "confirmationText": payload.get("preview", {}).get("confirmationText") if row["tier"] == "high" else None,
            "status": row["status"], "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"],
            "result": unseal(row["result"]) if row["result"] else None}
