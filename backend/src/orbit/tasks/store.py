"""Persistence for devices and tasks, plus serialisation of checkpoints (shared/schemas/task.schema.json)."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from orbit import reminders
from orbit.timekeeping import utc_timestamp

CONFIG = json.loads((Path(__file__).resolve().parents[4] / "shared/config/task-tool.json").read_text())
LIMITS = CONFIG["limits"]
TERMINAL = set(CONFIG["terminalStatuses"])

def clock() -> datetime:
    """Server time. Tests replace this attribute to freeze or advance the clock."""
    return datetime.now(timezone.utc)
EXEC_HOOK = None  # tests set this to simulate a crash after N applied steps
def now() -> datetime: return clock()
def stamp(value: datetime | str | None = None) -> str: return utc_timestamp(value or clock())
def approval_seconds() -> int: return int(os.getenv("ORBIT_TASK_APPROVAL_SECONDS", CONFIG["approvalSeconds"]))

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
  uid TEXT NOT NULL, id TEXT NOT NULL, installation_id TEXT NOT NULL, platform TEXT NOT NULL,
  display_name TEXT NOT NULL, secret_hash TEXT NOT NULL, status TEXT NOT NULL,
  created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
  PRIMARY KEY(uid, id), UNIQUE(uid, installation_id), UNIQUE(id));
CREATE TABLE IF NOT EXISTS tasks (
  uid TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL,
  status TEXT NOT NULL, revision INTEGER NOT NULL, last_event_seq INTEGER NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, origin_device TEXT NOT NULL, last_actor_device TEXT NOT NULL,
  focus_device TEXT, approval TEXT, exec_command_id TEXT,
  PRIMARY KEY(uid, id));
CREATE TABLE IF NOT EXISTS task_steps (
  uid TEXT NOT NULL, task_id TEXT NOT NULL, id TEXT NOT NULL, position INTEGER NOT NULL, kind TEXT NOT NULL,
  title TEXT NOT NULL, status TEXT NOT NULL, detail TEXT, result TEXT,
  PRIMARY KEY(uid, task_id, id));
CREATE TABLE IF NOT EXISTS task_events (
  uid TEXT NOT NULL, task_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL,
  revision INTEGER NOT NULL, actor TEXT NOT NULL, device_id TEXT, data TEXT NOT NULL,
  PRIMARY KEY(uid, task_id, seq));
CREATE TABLE IF NOT EXISTS task_commands (
  uid TEXT NOT NULL, command_id TEXT NOT NULL, task_id TEXT NOT NULL, request_hash TEXT NOT NULL, response TEXT NOT NULL,
  PRIMARY KEY(uid, command_id));
"""

@contextmanager
def database():
    with reminders.database() as db:
        db.executescript(SCHEMA)
        yield db

@contextmanager
def transaction():
    """One BEGIN IMMEDIATE transaction on its own connection. Commits on success and rolls back on any exception."""
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

def online(last_seen_at: str) -> bool:
    return (clock() - datetime.fromisoformat(last_seen_at.replace("Z", "+00:00"))).total_seconds() <= CONFIG["onlineWindowSeconds"]

def device_ref(db, uid: str, device_id: str | None, caller: str | None):
    if device_id is None:
        return None
    row = db.execute("SELECT * FROM devices WHERE uid=? AND id=?", (uid, device_id)).fetchone()
    if row is None:
        return {"id": device_id, "platform": "web", "displayName": "Unknown device", "online": False, "current": False, "removed": True}
    return {"id": row["id"], "platform": row["platform"], "displayName": row["display_name"],
            "online": row["status"] == "active" and online(row["last_seen_at"]), "current": row["id"] == caller, "removed": row["status"] != "active"}

def load(db, uid: str, task_id: str) -> dict | None:
    """The stored task with raw device IDs. Use `checkpoint` for the client view."""
    row = db.execute("SELECT * FROM tasks WHERE uid=? AND id=?", (uid, task_id)).fetchone()
    if row is None:
        return None
    steps = [{"id": s["id"], "position": s["position"], "kind": s["kind"], "title": s["title"], "status": s["status"],
              "detail": json.loads(s["detail"]) if s["detail"] else None, "result": json.loads(s["result"]) if s["result"] else None}
             for s in db.execute("SELECT * FROM task_steps WHERE uid=? AND task_id=? ORDER BY position", (uid, task_id))]
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], "summary": row["summary"], "status": row["status"],
            "revision": row["revision"], "lastEventSeq": row["last_event_seq"], "createdAt": row["created_at"], "updatedAt": row["updated_at"],
            "originDevice": row["origin_device"], "lastActorDevice": row["last_actor_device"], "focusDevice": row["focus_device"],
            "approval": json.loads(row["approval"]) if row["approval"] else None, "execCommandId": row["exec_command_id"], "steps": steps}

def save(db, uid: str, task: dict, *, new: bool = False):
    values = (task["kind"], task["title"], task["summary"], task["status"], task["revision"], task["lastEventSeq"], task["createdAt"], task["updatedAt"],
              task["originDevice"], task["lastActorDevice"], task["focusDevice"], json.dumps(task["approval"]) if task["approval"] else None, task["execCommandId"])
    if new:
        db.execute("INSERT INTO tasks (uid,id,kind,title,summary,status,revision,last_event_seq,created_at,updated_at,origin_device,last_actor_device,focus_device,approval,exec_command_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (uid, task["id"], *values))
    else:
        db.execute("UPDATE tasks SET kind=?,title=?,summary=?,status=?,revision=?,last_event_seq=?,created_at=?,updated_at=?,origin_device=?,last_actor_device=?,focus_device=?,approval=?,exec_command_id=? WHERE uid=? AND id=?", (*values, uid, task["id"]))
    db.execute("DELETE FROM task_steps WHERE uid=? AND task_id=?", (uid, task["id"]))
    for position, step in enumerate(task["steps"]):
        step["position"] = position
        db.execute("INSERT INTO task_steps VALUES (?,?,?,?,?,?,?,?,?)", (uid, task["id"], step["id"], position, step["kind"], step["title"], step["status"],
                   json.dumps(step["detail"]) if step.get("detail") else None, json.dumps(step["result"]) if step.get("result") else None))

def checkpoint(db, uid: str, task: dict, caller: str | None) -> dict:
    ref = lambda device_id: device_ref(db, uid, device_id, caller)
    approval = None
    if task["approval"]:
        approval = {key: value for key, value in task["approval"].items() if key not in ("requestedByDevice", "decidedByDevice")}
        approval["requestedByDevice"] = ref(task["approval"]["requestedByDevice"])
        if task["approval"].get("decidedByDevice"):
            approval["decidedByDevice"] = ref(task["approval"]["decidedByDevice"])
    steps = []
    for step in task["steps"]:
        item = {"id": step["id"], "position": step["position"], "kind": step["kind"], "title": step["title"],
                "consequential": step["kind"] != "checklist", "status": step["status"]}
        if step.get("detail"):
            item["detail"] = step["detail"]
        if step.get("result"):
            item["result"] = step["result"]
        steps.append(item)
    pending = task["status"] == "awaiting_approval" and approval
    return {"id": task["id"], "kind": task["kind"], "title": task["title"], "summary": task["summary"], "status": task["status"],
            "revision": task["revision"], "lastEventSeq": task["lastEventSeq"], "createdAt": task["createdAt"], "updatedAt": task["updatedAt"],
            "expiresAt": approval["expiresAt"] if pending else None,
            "originDevice": ref(task["originDevice"]), "lastActorDevice": ref(task["lastActorDevice"]), "focusDevice": ref(task["focusDevice"]),
            "steps": steps, "approval": approval}

def event_view(db, uid: str, row, caller: str | None) -> dict:
    return {"taskId": row["task_id"], "seq": row["seq"], "type": row["type"], "at": row["at"], "revision": row["revision"],
            "actor": row["actor"], "device": device_ref(db, uid, row["device_id"], caller), "data": json.loads(row["data"])}

def events_after(db, uid: str, task_id: str, after: int, limit: int = 200) -> list:
    return list(db.execute("SELECT * FROM task_events WHERE uid=? AND task_id=? AND seq>? ORDER BY seq LIMIT ?", (uid, task_id, after, limit)))

def cleanup(db):
    """Terminal tasks are kept for 30 days."""
    cutoff = stamp(clock() - timedelta(days=CONFIG["retention"]["keepDays"]))
    old = [row["id"] + "|" + row["uid"] for row in db.execute("SELECT uid,id FROM tasks WHERE status IN ('completed','cancelled','expired') AND updated_at<?", (cutoff,))]
    for key in old:
        task_id, uid = key.split("|")
        for table, column in (("task_steps", "task_id"), ("task_events", "task_id"), ("task_commands", "task_id")):
            db.execute(f"DELETE FROM {table} WHERE uid=? AND {column}=?", (uid, task_id))
        db.execute("DELETE FROM tasks WHERE uid=? AND id=?", (uid, task_id))
