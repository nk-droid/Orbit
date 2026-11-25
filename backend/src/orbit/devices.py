"""Authenticated device identity (design §4, option C): a server-issued credential per installation."""
import hashlib
import hmac
import secrets
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from orbit.accounts import Account, current_account
from orbit.tasks import store

router = APIRouter(prefix="/api/devices", tags=["devices"])
Owner = Annotated[Account, Depends(current_account)]
MAX_DEVICES = 50

def problem(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, **extra})

class Device(BaseModel):
    id: str
    platform: str
    displayName: str

def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()

def current_device(owner: Owner, x_orbit_device: Annotated[str | None, Header()] = None) -> Device:
    """Requires a credential `<deviceId>.<secret>` that belongs to the token's account and is active."""
    if not x_orbit_device or len(x_orbit_device) > 200 or "." not in x_orbit_device:
        raise problem(401, "device_unregistered", "Register this device first.")
    device_id, _, secret = x_orbit_device.partition(".")
    with store.database() as db:
        row = db.execute("SELECT * FROM devices WHERE id=? AND uid=?", (device_id, owner.uid)).fetchone()
        if row is None or not hmac.compare_digest(row["secret_hash"], hash_secret(secret)):
            raise problem(401, "device_unregistered", "Register this device first.")
        if row["status"] != "active":
            raise problem(403, "device_revoked", "This device was removed from your account.")
        last = datetime.fromisoformat(row["last_seen_at"].replace("Z", "+00:00"))
        if (store.clock() - last).total_seconds() >= store.CONFIG["lastSeenThrottleSeconds"]:
            db.execute("UPDATE devices SET last_seen_at=? WHERE uid=? AND id=? AND status='active'", (store.stamp(), owner.uid, device_id))
        return Device(id=row["id"], platform=row["platform"], displayName=row["display_name"])
CurrentDevice = Annotated[Device, Depends(current_device)]

class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    installationId: UUID
    platform: Literal["web", "android", "macos", "ios"]
    displayName: str = Field(min_length=1, max_length=store.LIMITS["displayName"])
    appVersion: str | None = Field(default=None, max_length=40)
    @field_validator("displayName")
    @classmethod
    def not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter a device name.")
        return value

class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")
    displayName: str = Field(min_length=1, max_length=store.LIMITS["displayName"])
    @field_validator("displayName")
    @classmethod
    def not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Enter a device name.")
        return value

def view(row, caller: str | None) -> dict:
    return {"id": row["id"], "platform": row["platform"], "displayName": row["display_name"], "status": row["status"],
            "lastSeenAt": row["last_seen_at"], "online": row["status"] == "active" and store.online(row["last_seen_at"]), "current": row["id"] == caller}

@router.post("/register")
def register(body: Registration, owner: Owner, response: Response):
    response.headers["Cache-Control"] = "no-store"
    secret = secrets.token_urlsafe(32)
    now = store.stamp()
    with store.transaction() as db:
        row = db.execute("SELECT * FROM devices WHERE uid=? AND installation_id=?", (owner.uid, str(body.installationId))).fetchone()
        if (row is None or row["status"] != "active") and db.execute("SELECT COUNT(*) FROM devices WHERE uid=? AND status='active'", (owner.uid,)).fetchone()[0] >= MAX_DEVICES:
            raise problem(409, "too_many_devices", f"An account can have at most {MAX_DEVICES} active devices. Remove one you no longer use first.")
        if row:  # same installation: keep the ID, rotate the secret, and reactivate after a sign-out
            db.execute("UPDATE devices SET secret_hash=?, status='active', platform=?, last_seen_at=? WHERE uid=? AND id=?", (hash_secret(secret), body.platform, now, owner.uid, row["id"]))
            device_id = row["id"]
        else:
            device_id = str(uuid4())
            db.execute("INSERT INTO devices VALUES (?,?,?,?,?,?,'active',?,?)", (owner.uid, device_id, str(body.installationId), body.platform, body.displayName, hash_secret(secret), now, now))
        row = db.execute("SELECT * FROM devices WHERE uid=? AND id=?", (owner.uid, device_id)).fetchone()
        return {"device": view(row, device_id), "credential": f"{device_id}.{secret}"}

@router.get("")
def list_devices(owner: Owner, device: CurrentDevice, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with store.database() as db:
        rows = db.execute("SELECT * FROM devices WHERE uid=? ORDER BY created_at, id", (owner.uid,)).fetchall()
    return {"items": [view(row, device.id) for row in rows]}

def change(owner: Account, device_id: str, sql: str, *params) -> dict:
    with store.transaction() as db:
        if db.execute("SELECT 1 FROM devices WHERE uid=? AND id=?", (owner.uid, device_id)).fetchone() is None:
            raise problem(404, "not_found", "That device was not found.")
        db.execute(sql, (*params, owner.uid, device_id))
        return view(db.execute("SELECT * FROM devices WHERE uid=? AND id=?", (owner.uid, device_id)).fetchone(), None)

@router.post("/current/revoke")
def revoke_current(owner: Owner, device: CurrentDevice, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"device": change(owner, device.id, "UPDATE devices SET status='revoked' WHERE uid=? AND id=?")}

@router.post("/{device_id}/revoke")
def revoke(device_id: str, owner: Owner, device: CurrentDevice, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"device": change(owner, device_id, "UPDATE devices SET status='revoked' WHERE uid=? AND id=?")}

@router.post("/{device_id}/label")
def label(device_id: str, body: Label, owner: Owner, device: CurrentDevice, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"device": change(owner, device_id, "UPDATE devices SET display_name=? WHERE uid=? AND id=?", body.displayName)}
