"""GitHub routes (spec §6, §7). Every route that touches user data depends on current_account and filters by uid.
The model reaches only POST /api/github/tool; approve, cancel, check and connection controls are card actions."""
import time
from html import escape
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from orbit.accounts import Account, current_account
from orbit.confirmations import Via
from . import gateway, intents, oauth, transport
from .config import INTENTS, GitHubError, install_url, ready
from .policy import listed_tier
from .screening import screen
from .store import action, connection, connections, database, disclosure_accepted, public_connection, resolve_connection
router = APIRouter(prefix="/api/github", tags=["GitHub MCP"])
Owner = Annotated[Account, Depends(current_account)]
class Model(BaseModel): model_config = ConfigDict(extra="forbid")
class Connect(Model):
    connectionId: UUID | None = None
    label: str = Field(default="", max_length=80)
    readOnly: bool = False
class Label(Model): label: str = Field(min_length=1, max_length=80)
class ReadOnly(Model): readOnly: bool
class Disclosure(Model): version: str = Field(max_length=64)
class Approval(Model):
    digest: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")
    typedConfirmation: str | None = Field(default=None, max_length=300)
    via: Via = "card"  # "typed" when the repository name came from the message box
class Decision(Model): via: Via = "card"
class ToolRequest(Model):
    operation: Literal["status", "connections", "intent", "tools", "call", "task"]
    connectionId: UUID | None = None
    intent: str | None = Field(default=None, max_length=40, pattern=r"^[a-z_]+$")
    params: dict[str, Any] = Field(default_factory=dict)
    toolName: str | None = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9_.:-]+$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    taskId: UUID | None = None
    operationId: UUID = Field(default_factory=uuid4)
    @model_validator(mode="after")
    def operation_fields(self):
        if self.operation == "call" and not self.toolName: raise ValueError("Choose a discovered GitHub tool.")
        if self.operation == "task" and self.taskId is None: raise ValueError("Choose a returned task ID.")
        if self.operation == "intent" and not self.intent: raise ValueError("Choose an intent.")
        try:
            if gateway.canonical_size(self.params) > 160000: raise ValueError("Parameters are too large.")
            if gateway.canonical_size(self.arguments) > 64000: raise ValueError("Arguments are too large.")
        except (RecursionError, TypeError): raise ValueError("Invalid tool arguments.")
        return self
async def status(uid, with_installations=False):
    configured, notice = ready(), INTENTS["disclosure"]
    rows = connections(uid) if configured else []
    values = []
    for row in rows:
        found = await oauth.installations(uid, row["id"]) if with_installations and row["status"] == "connected" else None
        values.append(public_connection(row, found))
    return {"status": "ok", "configured": configured, "installUrl": install_url() if configured else None,
            "disclosure": {**notice, "accepted": disclosure_accepted(uid, notice["version"]) if configured else False}, "connections": values,
            "message": "Choose a GitHub account for the task." if configured else "GitHub isn’t set up on this Orbit server yet. Add the GitHub App settings to connect accounts."}
def _about(item, one):
    """A discovery list keeps descriptions short: the full set is too long for a Live model turn. A single tool keeps its own."""
    text = item.description or ""
    return text[:1500] if one else text[:200] + ("…" if len(text) > 200 else "")
def _no_store(response): response.headers["Cache-Control"] = "no-store"
def _require_ready():
    if not ready(): raise GitHubError("not_configured", "GitHub isn’t set up on this Orbit server yet.", 503)
@router.get("/status")
async def github_status(owner: Owner, response: Response, installations: bool = False): _no_store(response); return await status(owner.uid, installations)
@router.post("/disclosure")
async def accept_disclosure(body: Disclosure, owner: Owner):
    _require_ready(); notice = INTENTS["disclosure"]
    if body.version != notice["version"]: raise GitHubError("disclosure_changed", "This notice has changed. Review the current version.", 409)
    with database() as db: db.execute("INSERT INTO github_disclosures VALUES (?,?,?) ON CONFLICT(uid) DO UPDATE SET version=excluded.version,accepted_at=excluded.accepted_at", (owner.uid, body.version, time.time()))
    return await status(owner.uid)
@router.post("/connect")
def connect(body: Connect, owner: Owner):
    _require_ready()
    if not disclosure_accepted(owner.uid, INTENTS["disclosure"]["version"]): raise GitHubError("disclosure_required", "Read and accept the GitHub content notice before connecting an account.", 403)
    return oauth.start(owner.uid, body.label, body.readOnly, str(body.connectionId) if body.connectionId else None)
@router.get("/oauth/callback", response_class=HTMLResponse, include_in_schema=False)
async def callback(state: str = Query(default="", max_length=512), code: str | None = Query(default=None, max_length=8192), error: str | None = Query(default=None, max_length=300)):
    # The query (code, state) is never logged; access logging is off in scripts/run-backend.sh.
    try: await oauth.exchange_code(code, state, error); message = "GitHub account connected. Return to Orbit to continue."
    except GitHubError as failure: message = failure.detail["message"]
    return HTMLResponse("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'><title>Orbit GitHub connection</title><h1>Orbit</h1><p>" + escape(message) + "</p>",
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"})
@router.post("/connections/{identifier}/disconnect")
async def disconnect(identifier: UUID, owner: Owner): return await oauth.disconnect(owner.uid, str(identifier))
@router.post("/connections/{identifier}/label")
async def label(identifier: UUID, body: Label, owner: Owner):
    connection(owner.uid, str(identifier), any_status=True); value = body.label.strip()
    if not value: raise GitHubError("invalid_label", "Enter an account label.")
    with database() as db: db.execute("UPDATE github_connections SET label=?,revision=revision+1,updated_at=? WHERE uid=? AND id=?", (value, time.time(), owner.uid, str(identifier)))
    transport.invalidate(owner.uid, str(identifier))
    return await status(owner.uid)
@router.post("/connections/{identifier}/read-only")
async def read_only(identifier: UUID, body: ReadOnly, owner: Owner):
    connection(owner.uid, str(identifier), any_status=True)
    with database() as db:
        db.execute("UPDATE github_connections SET read_only=?,revision=revision+1,updated_at=? WHERE uid=? AND id=?", (int(body.readOnly), time.time(), owner.uid, str(identifier)))
        if body.readOnly:  # pending changes can no longer run on a read-only connection
            db.execute("UPDATE github_actions SET status='cancelled',updated_at=? WHERE uid=? AND connection_id=? AND status='pending'", (time.time(), owner.uid, str(identifier)))
    transport.invalidate(owner.uid, str(identifier))  # the read-only header changes the server's tool list
    return await status(owner.uid)
@router.post("/tool")
async def tool(body: ToolRequest, owner: Owner, response: Response):
    _no_store(response)
    if body.operation in ("status", "connections"): return await status(owner.uid, body.operation == "connections")
    _require_ready()
    if not disclosure_accepted(owner.uid, INTENTS["disclosure"]["version"]): raise GitHubError("disclosure_required", "The user hasn’t accepted the GitHub notice yet. Ask them to open GitHub accounts and read it.", 403)
    connection_id = str(body.connectionId) if body.connectionId else None
    if body.operation == "task": return {"status": "task", "action": gateway.reconcile(action(owner.uid, str(body.taskId)))}
    if body.operation == "intent": return await intents.run(owner.uid, body)
    if body.operation == "tools":
        row = resolve_connection(owner.uid, connection_id)
        values = await transport.cached_catalog(owner.uid, row["id"])
        selected = [value for value in values if value.name == body.toolName] if body.toolName else values
        if body.toolName and not selected: raise GitHubError("tool_missing", "GitHub doesn’t list that tool for this account. Discover the available tools first.", 404)
        for item in selected: screen({"description": item.description, "schema": item.inputSchema})
        return {"status": "ok", "connectionId": row["id"], "account": row["login"], "untrustedData": True, "message": "Request a tool with toolName to get its exact input schema.",
                "tools": [{"name": item.name, "description": _about(item, body.toolName), "tier": listed_tier(item), **({"inputSchema": item.inputSchema} if body.toolName else {})} for item in selected]}
    return await gateway.invoke(owner.uid, connection_id, body.toolName, body.arguments, body.operationId)
@router.get("/actions")
def actions(owner: Owner, response: Response):
    _no_store(response)
    if not ready(): return {"actions": []}
    with database() as db:
        rows = db.execute("SELECT * FROM github_actions WHERE uid=? AND tier!='read' AND status IN ('pending','executing','unknown') ORDER BY created_at DESC LIMIT 30", (owner.uid,)).fetchall()
    return {"actions": [gateway.reconcile(row) for row in rows]}
@router.get("/actions/{identifier}")
def get_action(identifier: UUID, owner: Owner, response: Response):
    _no_store(response); return {"status": "task", "action": gateway.reconcile(action(owner.uid, str(identifier)))}
@router.post("/actions/{identifier}/approve")
async def approve(identifier: UUID, body: Approval, owner: Owner): return await gateway.approve(owner.uid, str(identifier), body.digest, body.typedConfirmation, body.via)
@router.post("/actions/{identifier}/cancel")
def cancel(identifier: UUID, owner: Owner, body: Decision | None = None): return gateway.cancel(owner.uid, str(identifier), body.via if body else "card")
@router.post("/actions/{identifier}/check")
async def check(identifier: UUID, owner: Owner): return await gateway.check(owner.uid, str(identifier))
