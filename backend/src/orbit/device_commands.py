"""Device-targeted commands: one of the user's devices asks another of their own devices to show a card or open a page.

The sender queues a command for a named target. The target polls its inbox while Orbit is open, leases each command,
runs it with its own local code, and reports the outcome. Commands expire if the target doesn't pick them up in time.
"""
import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from orbit.accounts import Account, current_account
from orbit.devices import CurrentDevice, problem
from orbit.tasks import store

CONFIG = json.loads((Path(__file__).resolve().parents[3] / "shared/config/device-tool.json").read_text())
LIMITS = CONFIG["limits"]
TERMINAL = set(CONFIG["terminalStatuses"])
router = APIRouter(prefix="/api/device-commands", tags=["device-commands"])
Owner = Annotated[Account, Depends(current_account)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS device_commands (
  uid TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
  sender_device TEXT NOT NULL, target_device TEXT NOT NULL, action TEXT NOT NULL, args TEXT NOT NULL,
  status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  expires_at TEXT NOT NULL, lease_until TEXT,
  PRIMARY KEY(uid, id), UNIQUE(uid, operation_id));
CREATE INDEX IF NOT EXISTS device_commands_target ON device_commands(uid, target_device, status);
"""

def ensure_schema():
    with store.database() as db:
        db.executescript(SCHEMA)

def private(response: Response): response.headers["Cache-Control"] = "no-store"
def later(seconds: float) -> str: return store.stamp(store.clock() + timedelta(seconds=seconds))

# ----- validation -------------------------------------------------------------------------------
CARD_FIELDS = {"kind", "title", "body", "items", "chart"}
UNSAFE = re.compile(r"[\s\\\x00-\x1f\x7f]")

def card_args(args: dict) -> dict:
    """A shallow check so obviously bad cards are refused at send time. The target re-validates with its own present()."""
    if not set(args) <= CARD_FIELDS:
        raise problem(422, "invalid_card", "Unsupported card field.")
    if args.get("kind") not in ("note", "checklist", "chart"):
        raise problem(422, "invalid_card", "A card is a note, checklist or chart.")
    title = args.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise problem(422, "invalid_card", "A card needs a title of at most 120 characters.")
    if not isinstance(args.get("body", ""), str) or len(args.get("body", "")) > 1200:
        raise problem(422, "invalid_card", "The card text is too long.")
    items = args.get("items", [])
    if not isinstance(items, list) or len(items) > 12 or any(not isinstance(item, str) or len(item) > 200 for item in items):
        raise problem(422, "invalid_card", "A checklist has at most 12 items of 200 characters.")
    if args["kind"] == "checklist" and not items:
        raise problem(422, "invalid_card", "A checklist needs at least one item.")
    if args["kind"] == "chart" and not isinstance(args.get("chart"), dict):
        raise problem(422, "invalid_card", "A chart card needs chart data.")
    if args["kind"] != "chart" and "chart" in args:
        raise problem(422, "invalid_card", "Only chart cards have chart data.")
    return args

def safe_url(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > LIMITS["url"] or UNSAFE.search(value):
        raise problem(422, "invalid_url", "That isn't a web address Orbit can open.")
    candidate = value if "://" in value else "https://" + value
    try:
        parts = urlsplit(candidate)  # ValueError for an address like https://[::1
        port = parts.port
    except ValueError:
        raise problem(422, "invalid_url", "That isn't a web address Orbit can open.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise problem(422, "invalid_url", "Only http and https web pages can be opened.")
    return candidate

def check_args(action: str, args: dict) -> dict:
    if len(json.dumps(args)) > LIMITS["argsBytes"]:
        raise problem(422, "too_large", "That is too much to send to another device.")
    if action == "show_card":
        return card_args(args)
    if set(args) != {"url"}:
        raise problem(422, "invalid_url", "Opening a page needs only url.")
    return {"url": safe_url(args["url"])}

# ----- devices ----------------------------------------------------------------------------------
def supports(platform: str) -> list[str]:
    return [name for name, action in CONFIG["actions"].items() if platform in action["platforms"]]

def device_view(row, caller: str) -> dict:
    return {"id": row["id"], "displayName": row["display_name"], "platform": row["platform"],
            "online": store.online(row["last_seen_at"]), "current": row["id"] == caller, "actions": supports(row["platform"])}

def others(db, uid: str, caller: str):
    return [row for row in db.execute("SELECT * FROM devices WHERE uid=? AND status='active' ORDER BY created_at, id", (uid,)) if row["id"] != caller]

def resolve(db, uid: str, caller: str, wanted: str):
    """Exact ID, then exact name, then a platform word such as "mac" or "phone". Never another user's device."""
    wanted_clean = wanted.strip().lower()
    rows = others(db, uid, caller)
    exact = [row for row in rows if row["id"] == wanted.strip()] or [row for row in rows if row["display_name"].strip().lower() == wanted_clean]
    if not exact:
        platforms = {platform for platform, words in CONFIG["aliases"].items() if wanted_clean in words or any(word in wanted_clean.split() for word in words)}
        exact = [row for row in rows if row["platform"] in platforms] or [row for row in rows if wanted_clean and wanted_clean in row["display_name"].lower()]
    if len(exact) > 1:
        awake = [row for row in exact if store.online(row["last_seen_at"])]
        if len(awake) == 1:
            return awake[0]
        raise problem(409, "ambiguous_device", "More than one device matches. Ask which one.", devices=[device_view(row, caller) for row in exact])
    if not exact:
        if wanted.strip() == caller:
            raise problem(400, "same_device", "That is this device. Show it here instead.")
        raise problem(404, "device_not_found", "No other signed-in device matches. Orbit must be signed in on that device with the same account.",
                      devices=[device_view(row, caller) for row in rows])
    return exact[0]

# ----- commands ---------------------------------------------------------------------------------
def housekeeping(db, uid: str):
    now = store.stamp()
    db.execute("UPDATE device_commands SET status='expired', updated_at=?, message='The device did not pick this up in time.' WHERE uid=? AND status IN ('queued','delivered') AND expires_at<=?", (now, uid, now))
    db.execute("UPDATE device_commands SET status='expired', updated_at=?, message='Nobody tapped it on the device.' WHERE uid=? AND status='needs_tap' AND expires_at<=?", (now, uid, now))

def label(row) -> str:
    args = json.loads(row["args"])
    return f"Show “{args.get('title', 'card')}”" if row["action"] == "show_card" else f"Open {args.get('url', '')}"

def view(db, uid: str, row, caller: str, with_args: bool = False) -> dict:
    item = {"id": row["id"], "action": row["action"], "label": label(row), "status": row["status"], "statusLabel": CONFIG["statusLabels"][row["status"]],
            "message": row["message"], "createdAt": row["created_at"], "updatedAt": row["updated_at"], "expiresAt": row["expires_at"],
            "sender": store.device_ref(db, uid, row["sender_device"], caller), "target": store.device_ref(db, uid, row["target_device"], caller)}
    if with_args:
        item["args"] = json.loads(row["args"])
    return item

def load(db, uid: str, command_id: str):
    row = db.execute("SELECT * FROM device_commands WHERE uid=? AND id=?", (uid, command_id)).fetchone()
    if row is None:
        raise problem(404, "not_found", "That device action was not found.")
    return row

class Send(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: UUID
    device: str = Field(min_length=1, max_length=80)
    action: Literal["show_card", "open_url"]
    args: dict[str, Any]

class Result(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["done", "needs_tap", "failed", "declined"]
    message: str = Field(default="", max_length=LIMITS["message"])

ALLOWED = {"queued": {"done", "needs_tap", "failed"}, "delivered": {"done", "needs_tap", "failed"}, "needs_tap": {"done", "failed", "declined"}}

@router.get("/devices")
def list_devices(owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    ensure_schema()
    with store.database() as db:
        return {"items": [device_view(row, device.id) for row in others(db, owner.uid, device.id)]}

@router.post("")
def send(body: Send, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    ensure_schema()
    digest = hashlib.sha256(json.dumps({"device": body.device, "action": body.action, "args": body.args}, sort_keys=True).encode()).hexdigest()
    with store.transaction() as db:
        housekeeping(db, owner.uid)
        old = db.execute("SELECT * FROM device_commands WHERE uid=? AND operation_id=?", (owner.uid, str(body.operationId))).fetchone()
        if old is not None:
            if old["request_hash"] != digest or old["sender_device"] != device.id:
                raise problem(409, "operation_conflict", "That operation ID was already used for a different request.")
            return {"command": view(db, owner.uid, old, device.id)}
        target = resolve(db, owner.uid, device.id, body.device)
        if body.action not in supports(target["platform"]):
            raise problem(422, "unsupported_on_device", f"{target['display_name']} can't do that. Opening pages works only on a Mac.", device=device_view(target, device.id))
        args = check_args(body.action, body.args)
        waiting = db.execute("SELECT COUNT(*) FROM device_commands WHERE uid=? AND target_device=? AND status IN ('queued','delivered')", (owner.uid, target["id"])).fetchone()[0]
        if waiting >= LIMITS["pendingPerDevice"]:
            raise problem(429, "too_many_pending", "That device already has many actions waiting. Open Orbit there first.")
        now, command_id = store.stamp(), str(uuid4())
        db.execute("INSERT INTO device_commands (uid,id,operation_id,request_hash,sender_device,target_device,action,args,status,message,created_at,updated_at,expires_at) VALUES (?,?,?,?,?,?,?,?,'queued','',?,?,?)",
                   (owner.uid, command_id, str(body.operationId), digest, device.id, target["id"], body.action, json.dumps(args), now, now, later(CONFIG["ttlSeconds"])))
        return {"command": view(db, owner.uid, load(db, owner.uid, command_id), device.id)}

@router.get("/inbox")
def inbox(owner: Owner, device: CurrentDevice, response: Response):
    """Leases waiting commands for this device. A lease that runs out without a result makes the command available again."""
    private(response)
    ensure_schema()
    with store.transaction() as db:
        housekeeping(db, owner.uid)
        now = store.stamp()
        rows = db.execute("SELECT * FROM device_commands WHERE uid=? AND target_device=? AND (status='queued' OR (status='delivered' AND lease_until<=?)) AND expires_at>? ORDER BY created_at, id LIMIT ?",
                          (owner.uid, device.id, now, now, LIMITS["inbox"])).fetchall()
        for row in rows:
            db.execute("UPDATE device_commands SET status='delivered', lease_until=?, updated_at=? WHERE uid=? AND id=?", (later(CONFIG["leaseSeconds"]), now, owner.uid, row["id"]))
        return {"items": [view(db, owner.uid, load(db, owner.uid, row["id"]), device.id, with_args=True) for row in rows]}

@router.get("/{command_id}")
def get_command(command_id: str, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    ensure_schema()
    with store.transaction() as db:
        housekeeping(db, owner.uid)
        return {"command": view(db, owner.uid, load(db, owner.uid, command_id), device.id)}

@router.post("/{command_id}/result")
def report(command_id: str, body: Result, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    ensure_schema()
    with store.transaction() as db:
        housekeeping(db, owner.uid)
        row = load(db, owner.uid, command_id)
        if row["target_device"] != device.id:
            raise problem(403, "not_target", "Only the device this was sent to can report its outcome.")
        if row["status"] == body.status:
            return {"command": view(db, owner.uid, row, device.id)}
        if body.status not in ALLOWED.get(row["status"], set()):
            raise problem(409, "already_finished", "This device action has already finished.", command=view(db, owner.uid, row, device.id))
        now = store.stamp()
        expires = later(CONFIG["tapSeconds"]) if body.status == "needs_tap" else row["expires_at"]
        db.execute("UPDATE device_commands SET status=?, message=?, updated_at=?, expires_at=?, lease_until=NULL WHERE uid=? AND id=?",
                   (body.status, body.message.strip(), now, expires, owner.uid, command_id))
        return {"command": view(db, owner.uid, load(db, owner.uid, command_id), device.id)}
