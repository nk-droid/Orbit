"""Task commands, status transitions, approval digests and the reminder-plan executor (design §6 and §7)."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from orbit.reminders import ReminderOperation, apply_reminder_operation
from orbit.tasks import store
from orbit.workspace.gateway import canonical

LIMITS = store.LIMITS
SOURCES = store.CONFIG["commandSources"]
TRANSITIONS = json.loads((Path(__file__).resolve().parents[4] / "shared/fixtures/task-transitions.json").read_text())
ALLOWED = {(row["from"], row["on"]): set() for row in TRANSITIONS["allowed"]}
for _row in TRANSITIONS["allowed"]:
    ALLOWED[(_row["from"], _row["on"])].add(_row["to"])
TASK_NAMESPACE = UUID("8f1b6a52-3c47-4b0e-9d1a-0c5e7a2f9b64")

class Rejection(Exception):
    """A rejected command. Raised only before any write other than lazy expiry, so the transaction is safe to commit."""
    def __init__(self, status: int, code: str, message: str, current: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.current = status, code, message, current
    def http(self) -> HTTPException:
        detail = {"code": self.code, "message": self.message}
        if self.current is not None:
            detail["current"] = self.current
        return HTTPException(self.status, detail)

class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commandId: UUID
    taskId: UUID
    type: Literal["create", "revise", "submit", "approve", "reject", "set_step", "focus", "cancel"]
    expectedRevision: int = Field(ge=0)
    payload: dict = Field(default_factory=dict)
    source: Literal["assistant", "user"]
    @model_validator(mode="after")
    def revision_rule(self):
        if (self.type == "create") != (self.expectedRevision == 0):
            raise ValueError("A new task uses revision 0; every other command uses the current revision.")
        return self

def _text(value: str, limit: int, label: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"Enter {label}.")
    if len(value) > limit:
        raise ValueError(f"{label} is too long.")
    return value
class StepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID | None = None
    kind: Literal["checklist", "reminder.create"]
    title: str
    dueAt: AwareDatetime | None = None
    timezone: str | None = Field(default=None, max_length=100)
    @field_validator("title")
    @classmethod
    def title_ok(cls, value): return _text(value, LIMITS["stepTitle"], "a step title")
    @field_validator("dueAt")
    @classmethod
    def due_in_range(cls, value):
        try: value and value.astimezone(timezone.utc)  # year 1 at +14:00 or year 9999 at -12:00 overflows when stored as UTC
        except OverflowError as error: raise ValueError("That due date is out of range once converted to UTC.") from error
        return value
    @model_validator(mode="after")
    def fields_for_kind(self):
        if self.kind == "checklist":
            if self.dueAt is not None or self.timezone is not None:
                raise ValueError("A checklist step has no due time.")
        else:
            if self.dueAt is None or self.timezone is None:
                raise ValueError("A reminder step needs a due time and timezone.")
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise ValueError("Use a valid IANA timezone.") from error
        return self
class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    summary: str = Field(default="", max_length=LIMITS["summary"])
    steps: list[StepIn] = Field(min_length=LIMITS["minSteps"], max_length=LIMITS["maxSteps"])
    @field_validator("title")
    @classmethod
    def title_ok(cls, value): return _text(value, LIMITS["title"], "a task title")
    @model_validator(mode="after")
    def reminder_limit(self):
        if sum(step.kind == "reminder.create" for step in self.steps) > LIMITS["maxReminderSteps"]:
            raise ValueError(f"A plan can create at most {LIMITS['maxReminderSteps']} reminders.")
        return self
class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    via: Literal["card", "voice", "typed"] = "card"  # how the user said yes: the card button, or their own spoken or typed answer
class Reject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    via: Literal["card", "voice", "typed"] = "card"
    reason: str | None = Field(default=None, max_length=LIMITS["reason"])
class SetStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stepId: UUID
    done: bool
class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")
PAYLOADS = {"create": Plan, "revise": Plan, "approve": Approve, "reject": Reject, "set_step": SetStep, "submit": Empty, "focus": Empty, "cancel": Empty}

def request_hash(command: Command) -> str:
    return hashlib.sha256(canonical(command.model_dump(mode="json")).encode()).hexdigest()
def consequential(step: dict) -> bool: return step["kind"] != "checklist"
def pending_steps(task: dict) -> list: return [s for s in task["steps"] if consequential(s) and s["status"] != "succeeded"]
def approval_digest(task: dict, revision: int) -> str:
    steps = [{"id": s["id"], "kind": s["kind"], "title": s["title"], "dueAt": s["detail"]["dueAt"], "timezone": s["detail"]["timezone"], "reminderId": s["detail"]["reminderId"]} for s in pending_steps(task)]
    return hashlib.sha256(canonical({"taskId": task["id"], "requestedRevision": revision, "steps": steps}).encode()).hexdigest()

def emit(db, uid: str, task: dict, type: str, actor: str, device_id: str | None, data: dict | None = None):
    task["lastEventSeq"] += 1
    db.execute("INSERT INTO task_events VALUES (?,?,?,?,?,?,?,?,?)", (uid, task["id"], task["lastEventSeq"], type, store.stamp(), task["revision"], actor, device_id, json.dumps(data or {})))
def bump(task: dict, device_id: str | None):
    task["revision"] += 1
    task["updatedAt"] = store.stamp()
    if device_id:
        task["lastActorDevice"] = device_id
def move(task: dict, trigger: str, target: str):
    """The transition table is the only source of allowed moves."""
    if target not in ALLOWED.get((task["status"], trigger), ()):
        raise Rejection(409, "invalid_transition", f"A {task['status']} task can't move to {target} here.")
    task["status"] = target

def invalid(error: ValidationError) -> Rejection:
    first = error.errors()[0]
    return Rejection(422, "invalid_command", str(first.get("msg", "Invalid command")).removeprefix("Value error, "))

def build_steps(plan: Plan, existing: list, task_id: str) -> list:
    """Plan steps in order. Steps that succeeded or are done are locked: they can't change, and they stay if the plan leaves them out."""
    old = {s["id"]: s for s in existing}
    locked = lambda s: s["status"] in ("succeeded", "done")
    out, mentioned = [], set()
    for item in plan.steps:
        previous = old.get(str(item.id)) if item.id else None
        if item.id and previous is None:
            raise Rejection(422, "invalid_command", "That step doesn't belong to this task.")
        if previous is not None:
            if previous["kind"] != item.kind:
                raise Rejection(422, "invalid_command", "A step can't change kind.")
            mentioned.add(previous["id"])
            if locked(previous):
                same = previous["title"] == item.title and (item.kind == "checklist" or (previous["detail"]["dueAt"] == store.stamp(item.dueAt) and previous["detail"]["timezone"] == item.timezone))
                if not same:
                    raise Rejection(422, "step_locked", "A step that is already done or applied can't be changed.")
                out.append(previous)
                continue
        step = {"id": previous["id"] if previous else str(uuid4()), "kind": item.kind, "title": item.title, "status": "planned", "detail": None, "result": None}
        if item.kind != "checklist":
            reuse = previous is not None and previous["status"] != "failed"
            step["detail"] = {"dueAt": store.stamp(item.dueAt), "timezone": item.timezone, "reminderId": previous["detail"]["reminderId"] if reuse else str(uuid4())}
        out.append(step)
    for previous in existing:
        if locked(previous) and previous["id"] not in mentioned:
            out.insert(min(previous["position"], len(out)), previous)
    return out

def current_view(db, uid, task, device_id): return store.checkpoint(db, uid, task, device_id)
def reject_with(db, uid, task, device_id, status, code, message) -> Rejection:
    return Rejection(status, code, message, current_view(db, uid, task, device_id) if task else None)

def reconcile(db, uid: str, task: dict):
    """Lazy expiry on the server clock."""
    approval = task["approval"]
    if task["status"] == "awaiting_approval" and approval and approval["decision"] == "pending" and store.clock() >= datetime.fromisoformat(approval["expiresAt"].replace("Z", "+00:00")):
        move(task, "expire", "expired")
        approval["decision"] = "expired"
        for step in task["steps"]:
            if step["status"] == "awaiting_approval":
                step["status"] = "cancelled"
        bump(task, None)
        emit(db, uid, task, "approval.expired", "system", None)
        emit(db, uid, task, "task.expired", "system", None)
        store.save(db, uid, task)

def reissue(task: dict):
    """A checklist change or a focus change keeps the approval pending, with a digest for the new revision."""
    if task["status"] == "awaiting_approval" and task["approval"] and task["approval"]["decision"] == "pending":
        task["approval"]["requestedRevision"] = task["revision"]
        task["approval"]["digest"] = approval_digest(task, task["revision"])

def all_finished(task: dict) -> bool:
    return all(s["status"] in ("done", "succeeded", "skipped") for s in task["steps"])

def run_command(db, uid: str, device, command: Command, body_hash: str) -> dict:
    previous = db.execute("SELECT * FROM task_commands WHERE uid=? AND command_id=?", (uid, str(command.commandId))).fetchone()
    if previous:
        if previous["request_hash"] != body_hash:
            raise Rejection(409, "command_reused", "This command ID was already used for a different change.")
        return {**json.loads(previous["response"]), "replayed": True}
    if command.source not in SOURCES[command.type]:
        raise Rejection(403, "user_action_required", "This needs you. Use the buttons on the task card.")
    try:
        payload = PAYLOADS[command.type].model_validate(command.payload)
    except ValidationError as error:
        raise invalid(error) from error
    task_id = str(command.taskId)
    task = store.load(db, uid, task_id)
    actor, device_id, now = command.source, device.id, store.stamp()
    if command.type == "create":
        if task is not None:
            raise reject_with(db, uid, task, device_id, 409, "revision_conflict", "This task already exists.")
        task = {"id": task_id, "kind": "reminder_plan", "title": payload.title, "summary": payload.summary, "status": "draft", "revision": 1, "lastEventSeq": 0,
                "createdAt": now, "updatedAt": now, "originDevice": device_id, "lastActorDevice": device_id, "focusDevice": None, "approval": None, "execCommandId": None,
                "steps": build_steps(payload, [], task_id)}
        before = 0
        if not ("create" in {row["on"] for row in TRANSITIONS["allowed"] if row["from"] is None}):
            raise Rejection(409, "invalid_transition", "A task can't be created.")
        emit(db, uid, task, "task.created", actor, device_id, {"steps": len(task["steps"])})
        store.save(db, uid, task, new=True)
    else:
        if task is None:
            raise Rejection(404, "not_found", "That task was not found.")
        before = task["lastEventSeq"]
        reconcile(db, uid, task)
        if task["status"] == "executing":
            raise reject_with(db, uid, task, device_id, 409, "task_busy", "Orbit is applying this task. Try again in a moment.")
        if command.type == "approve":
            stale = command.expectedRevision != task["revision"] or (task["approval"] and task["approval"]["digest"] != payload.digest)
            if stale and task["status"] != "executing":
                raise reject_with(db, uid, task, device_id, 409, "approval_stale", "The plan changed. Review the latest version before approving.")
        elif command.expectedRevision != task["revision"]:
            raise reject_with(db, uid, task, device_id, 409, "revision_conflict", "Changed on another device. Review the latest version.")
        if (task["status"], command.type) not in ALLOWED:
            raise reject_with(db, uid, task, device_id, 409, "invalid_transition", f"A {task['status']} task can't take that action.")
        handler = HANDLERS[command.type]
        try:
            handler(db, uid, task, payload, command, device_id)
        except Rejection as rejection:
            if rejection.current is None:
                rejection.current = current_view(db, uid, task, device_id)
            raise
        store.save(db, uid, task)
    events = [store.event_view(db, uid, row, device_id) for row in store.events_after(db, uid, task_id, before, 1000)]
    response = {"task": current_view(db, uid, task, device_id), "events": events, "replayed": False}
    if task["status"] == "executing":
        task["execCommandId"] = json.dumps({"commandId": str(command.commandId), "afterSeq": before, "deviceId": device_id})
        store.save(db, uid, task)
    db.execute("INSERT INTO task_commands VALUES (?,?,?,?,?)", (uid, str(command.commandId), task_id, body_hash, json.dumps(response)))
    return response

def on_revise(db, uid, task, plan, command, device_id):
    had_approval = bool(task["approval"])
    task["title"], task["summary"] = plan.title, plan.summary
    task["steps"] = build_steps(plan, task["steps"], task["id"])
    move(task, "revise", "draft")
    task["approval"] = None
    bump(task, device_id)
    emit(db, uid, task, "task.revised", command.source, device_id, {"approvalCleared": had_approval})
def on_submit(db, uid, task, payload, command, device_id):
    pending = pending_steps(task)
    if pending:
        move(task, "submit", "awaiting_approval")
        bump(task, device_id)
        for step in pending:
            step["status"] = "awaiting_approval"
        now = store.clock()
        task["approval"] = {"digest": approval_digest(task, task["revision"]), "requestedRevision": task["revision"], "requestedAt": store.stamp(now),
                            "expiresAt": store.stamp(now + timedelta(seconds=store.approval_seconds())), "requestedByDevice": device_id, "decision": "pending"}
        emit(db, uid, task, "approval.requested", command.source, device_id, {"reminders": len(pending)})
    else:
        move(task, "submit", "completed" if all_finished(task) else "in_progress")
        bump(task, device_id)
        if task["status"] == "completed":
            emit(db, uid, task, "task.completed", command.source, device_id)
def on_approve(db, uid, task, payload, command, device_id):
    move(task, "approve", "executing")
    bump(task, device_id)
    task["approval"].update({"decision": "granted", "decidedAt": store.stamp(), "decidedByDevice": device_id, "decidedVia": payload.via})
    emit(db, uid, task, "approval.granted", "user", device_id)
    for step in task["steps"]:
        if step["status"] == "awaiting_approval":
            step["status"] = "applying"
            emit(db, uid, task, "step.applying", "system", None, {"stepId": step["id"]})
def on_reject(db, uid, task, payload, command, device_id):
    move(task, "reject", "draft")
    bump(task, device_id)
    task["approval"].update({"decision": "rejected", "decidedAt": store.stamp(), "decidedByDevice": device_id, "decidedVia": payload.via})
    if payload.reason:
        task["approval"]["reason"] = payload.reason.strip()[:LIMITS["reason"]]
    for step in task["steps"]:
        if step["status"] == "awaiting_approval":
            step["status"] = "planned"
    emit(db, uid, task, "approval.rejected", "user", device_id, {"reason": task["approval"].get("reason")})
def on_set_step(db, uid, task, payload, command, device_id):
    step = next((s for s in task["steps"] if s["id"] == str(payload.stepId)), None)
    if step is None or consequential(step):
        raise Rejection(422, "invalid_command", "Choose a checklist step of this task.")
    target = "done" if payload.done else "planned"
    if step["status"] == target:
        raise Rejection(409, "invalid_transition", "That step is already in that state.")
    step["status"] = target
    become = "completed" if task["status"] == "in_progress" and all_finished(task) else task["status"]
    move(task, "set_step", become)
    bump(task, device_id)
    reissue(task)
    emit(db, uid, task, "step.done" if payload.done else "step.reopened", "user", device_id, {"stepId": step["id"]})
    if become == "completed":
        emit(db, uid, task, "task.completed", "user", device_id)
def on_focus(db, uid, task, payload, command, device_id):
    move(task, "focus", task["status"])
    task["focusDevice"] = device_id
    bump(task, device_id)
    reissue(task)
    emit(db, uid, task, "task.focus_changed", "user", device_id)
def on_cancel(db, uid, task, payload, command, device_id):
    move(task, "cancel", "cancelled")
    task["approval"] = None
    for step in task["steps"]:
        if step["status"] in ("planned", "awaiting_approval"):
            step["status"] = "cancelled"
    bump(task, device_id)
    emit(db, uid, task, "task.cancelled", command.source, device_id)
HANDLERS = {"revise": on_revise, "submit": on_submit, "approve": on_approve, "reject": on_reject, "set_step": on_set_step, "focus": on_focus, "cancel": on_cancel, "create": None}

def apply_command(uid: str, device, command: Command) -> dict:
    """Runs one command in a single BEGIN IMMEDIATE transaction, then the executor if the task was approved."""
    body_hash = request_hash(command)
    rejection = None
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            response = run_command(db, uid, device, command, body_hash)
            db.execute("COMMIT")
        except Rejection as error:
            db.execute("COMMIT")  # keeps lazy expiry; nothing else was written
            rejection = error
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    if rejection:
        raise rejection
    if not response["replayed"] and response["task"]["status"] == "executing":
        run_executor(uid, response["task"]["id"])
        with store.database() as db:
            return {**json.loads(db.execute("SELECT response FROM task_commands WHERE uid=? AND command_id=?", (uid, str(command.commandId))).fetchone()["response"]), "replayed": False}
    return response

def finalize(db, uid: str, task: dict):
    """All consequential steps are resolved: pick the final status, and store the approving command's final response."""
    if any(consequential(s) and s["status"] == "failed" for s in task["steps"]):
        target, event = "needs_attention", "task.needs_attention"
    elif all_finished(task):
        target, event = "completed", "task.completed"
    else:
        target, event = "in_progress", None
    trigger = {"needs_attention": "executor_needs_attention", "completed": "executor_completed", "in_progress": "executor_in_progress"}[target]
    move(task, trigger, target)
    if event:
        emit(db, uid, task, event, "system", None)
    marker = json.loads(task["execCommandId"]) if task["execCommandId"] else None
    task["execCommandId"] = None
    store.save(db, uid, task)
    if marker:
        events = [store.event_view(db, uid, row, marker["deviceId"]) for row in store.events_after(db, uid, task["id"], marker["afterSeq"], 1000)]
        response = {"task": current_view(db, uid, task, marker["deviceId"]), "events": events, "replayed": False}
        db.execute("UPDATE task_commands SET response=? WHERE uid=? AND command_id=?", (json.dumps(response), uid, marker["commandId"]))

def apply_step(db, uid: str, task: dict, step: dict):
    detail, approval = step["detail"], task["approval"]
    try:
        operation = ReminderOperation(operationId=uuid5(TASK_NAMESPACE, f"{task['id']}:{step['id']}:{approval['digest']}"), id=UUID(detail["reminderId"]), action="create",
                                      expectedRevision=0, title=step["title"], dueAt=detail["dueAt"], timezone=detail["timezone"])
        result = apply_reminder_operation(db, uid, operation)
        step["status"], step["result"] = "succeeded", {"reminderId": detail["reminderId"], "reminderRevision": result["reminder"]["revision"]}
        task["revision"] += 1
        task["updatedAt"] = store.stamp()
        emit(db, uid, task, "step.succeeded", "system", None, {"stepId": step["id"], "reminderId": detail["reminderId"]})
    except (HTTPException, ValidationError) as error:
        conflict = isinstance(error, HTTPException) and error.status_code == 409
        message = (error.detail.get("message") if isinstance(error, HTTPException) and isinstance(error.detail, dict) else str(error.detail) if isinstance(error, HTTPException) else "This reminder is not valid.")
        step["status"], step["result"] = "failed", {"error": message, "code": "reminder_conflict" if conflict else "invalid_reminder"}
        task["revision"] += 1
        task["updatedAt"] = store.stamp()
        emit(db, uid, task, "step.failed", "system", None, {"stepId": step["id"], "code": step["result"]["code"]})

def run_executor(uid: str, task_id: str):
    """Applies approved steps in order, each in its own transaction with its reminder. Safe to run twice or after a restart."""
    applied = 0
    while True:
        with store.transaction() as db:
            task = store.load(db, uid, task_id)
            if task is None or task["status"] != "executing":
                return
            step = next((s for s in task["steps"] if s["status"] == "applying"), None)
            if step is not None:
                apply_step(db, uid, task, step)
                store.save(db, uid, task)
                applied += 1
            if not any(s["status"] == "applying" for s in task["steps"]):
                finalize(db, uid, task)
                done = True
            else:
                done = False
        hook = store.EXEC_HOOK
        if step is not None and hook:
            hook(applied)
        if done:
            return

def housekeeping(uid: str | None = None):
    """Lazy expiry and executor resume. With no account it covers every account (start-up)."""
    with store.transaction() as db:
        rows = db.execute("SELECT uid,id FROM tasks WHERE status='awaiting_approval'" + (" AND uid=?" if uid else ""), (uid,) if uid else ()).fetchall()
        for row in rows:
            task = store.load(db, row["uid"], row["id"])
            reconcile(db, row["uid"], task)
        running = db.execute("SELECT uid,id FROM tasks WHERE status='executing'" + (" AND uid=?" if uid else ""), (uid,) if uid else ()).fetchall()
    for row in running:
        run_executor(row["uid"], row["id"])
