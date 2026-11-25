"""Owned, versioned reminders. Safe offline retries use a persisted operation ID."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from orbit import activity
from orbit.accounts import Account, current_account
from orbit.timekeeping import utc_timestamp, canonical_reminder, migrate_reminder_timestamps

router = APIRouter(prefix="/api/reminders", tags=["reminders"])
Owner = Annotated[Account, Depends(current_account)]


def database_path() -> Path:
    return Path(os.getenv("ORBIT_DB_PATH", Path(__file__).resolve().parents[2] / ".data/orbit.sqlite3"))


@contextmanager
def database():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    path.chmod(0o600)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS reminders (
          uid TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
          due_at TEXT NOT NULL, timezone TEXT NOT NULL, status TEXT NOT NULL,
          revision INTEGER NOT NULL, due_version INTEGER NOT NULL,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          PRIMARY KEY(uid, id));
        CREATE TABLE IF NOT EXISTS reminder_operations (
          uid TEXT NOT NULL, operation_id TEXT NOT NULL, request_hash TEXT NOT NULL,
          response TEXT NOT NULL, PRIMARY KEY(uid, operation_id));
    """)
    try:
        migrate_reminder_timestamps(db)
        yield db
    finally:
        db.close()


class ReminderOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operationId: UUID
    id: UUID
    action: Literal["create", "edit", "complete", "cancel", "snooze", "reopen"]
    expectedRevision: int = Field(ge=0)
    title: str | None = Field(default=None, max_length=200)
    dueAt: AwareDatetime | None = None
    timezone: str | None = Field(default=None, max_length=100)

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Enter a reminder title.")
        return value

    @field_validator("dueAt")
    @classmethod
    def normalize_due(cls, value):
        try: return value.astimezone(timezone.utc) if value else value
        except OverflowError as error: raise ValueError("That due date is out of range once converted to UTC.") from error

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise ValueError("Use a valid IANA timezone.") from error
        return value

    @model_validator(mode="after")
    def fields_for_action(self):
        if self.action == "create" and (self.expectedRevision != 0 or self.title is None or self.dueAt is None or self.timezone is None):
            raise ValueError("A new reminder needs a title, due date/time, timezone, and revision 0.")
        if self.action != "create" and self.expectedRevision < 1:
            raise ValueError("Use the reminder's current revision.")
        if self.action == "edit" and self.title is None and self.dueAt is None and self.timezone is None:
            raise ValueError("Choose a field to edit.")
        if self.action == "snooze" and self.dueAt is None:
            raise ValueError("Choose the new due time.")
        if self.action == "snooze" and self.title is not None:
            raise ValueError("Use edit to change a reminder title.")
        if self.action in ("complete", "cancel", "reopen") and any(value is not None for value in (self.title, self.dueAt, self.timezone)):
            raise ValueError("This action does not edit reminder fields.")
        return self


def record(row) -> dict:
    return canonical_reminder({"id": row["id"], "title": row["title"], "dueAt": row["due_at"],
            "timezone": row["timezone"], "status": row["status"], "revision": row["revision"],
            "dueVersion": row["due_version"], "createdAt": row["created_at"], "updatedAt": row["updated_at"]})


@router.get("")
def list_reminders(owner: Owner, response: Response, after: str = "", limit: Annotated[int, Query(ge=1, le=200)] = 200):
    response.headers["Cache-Control"] = "no-store"
    with database() as db:
        rows = db.execute("SELECT * FROM reminders WHERE uid=? AND id>? ORDER BY id LIMIT ?", (owner.uid, after, limit + 1)).fetchall()
    return {"items": [record(row) for row in rows[:limit]], "nextCursor": rows[limit - 1]["id"] if len(rows) > limit else None}


def _apply(db, uid: str, operation: ReminderOperation) -> tuple[dict, bool]:
    """Applies one operation inside the caller's open transaction. Returns (result, applied_now). Raises HTTPException; a raise leaves no writes."""
    payload = operation.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    key, reminder_id = str(operation.operationId), str(operation.id)
    previous = db.execute("SELECT * FROM reminder_operations WHERE uid=? AND operation_id=?", (uid, key)).fetchone()
    if previous:
        if previous["request_hash"] != digest:
            raise HTTPException(409, "This operation ID was already used for a different change.")
        result = json.loads(previous["response"])
        result["reminder"] = canonical_reminder(result["reminder"])
        return result, False
    old = db.execute("SELECT * FROM reminders WHERE uid=? AND id=?", (uid, reminder_id)).fetchone()
    now = utc_timestamp(datetime.now(timezone.utc))
    if operation.action == "create":
        if old:
            raise HTTPException(409, {"message": "This reminder already exists.", "current": record(old)})
        db.execute("INSERT INTO reminders VALUES (?, ?, ?, ?, ?, 'pending', 1, 1, ?, ?)",
            (uid, reminder_id, operation.title, utc_timestamp(operation.dueAt), operation.timezone, now, now))
    else:
        if old is None:
            raise HTTPException(404, "Reminder not found.")
        if old["revision"] != operation.expectedRevision:
            raise HTTPException(409, {"message": "Changed on another device. Review the latest reminder before trying again.", "current": record(old)})
        if operation.action in ("edit", "snooze", "complete") and old["status"] != "pending":
            raise HTTPException(409, {"message": "This reminder is no longer active.", "current": record(old)})
        status = {"complete": "completed", "cancel": "cancelled", "reopen": "pending"}.get(operation.action, old["status"])
        due = utc_timestamp(operation.dueAt) if operation.dueAt else utc_timestamp(old["due_at"])
        due_version = old["due_version"] + int(due != utc_timestamp(old["due_at"]) or (status == "pending" and old["status"] != "pending"))
        db.execute("UPDATE reminders SET title=?, due_at=?, timezone=?, status=?, revision=revision+1, due_version=?, updated_at=? WHERE uid=? AND id=?",
            (operation.title if operation.title is not None else old["title"], due, operation.timezone or old["timezone"], status, due_version, now, uid, reminder_id))
    result = {"reminder": record(db.execute("SELECT * FROM reminders WHERE uid=? AND id=?", (uid, reminder_id)).fetchone())}
    db.execute("INSERT INTO reminder_operations VALUES (?, ?, ?, ?)", (uid, key, digest, json.dumps(result)))
    return result, True
def apply_reminder_operation(db, uid: str, operation: ReminderOperation) -> dict:
    """Runs inside the caller's transaction and never commits or rolls back. Raises the same HTTPExceptions as the route."""
    return _apply(db, uid, operation)[0]
@router.post("/operations")
def apply_operation(operation: ReminderOperation, owner: Owner, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            result, applied = _apply(db, owner.uid, operation)
            db.execute("COMMIT")
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    if applied:
        reminder = result["reminder"]
        delay = round((datetime.fromisoformat(reminder["dueAt"].replace("Z", "+00:00")) - datetime.now(timezone.utc)).total_seconds() / 60)
        activity.record(owner.uid, "reminders", operation.action, {"title": reminder["title"], "delayMinutes": delay, "timezone": reminder["timezone"]}, "write", "ok", str(operation.id))
    return result
