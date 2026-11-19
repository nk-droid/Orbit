"""Writes and checks shared/fixtures/task-contract.json: one scripted multi-device scenario with real responses.

Run with ORBIT_UPDATE_FIXTURES=1 to regenerate. Every client replays the fixture through its parser and indicator rules.
"""
import itertools
import json
import os
from pathlib import Path
from uuid import UUID
import pytest
from fastapi.testclient import TestClient
from orbit import devices as devices_module
from orbit.main import app
from orbit.tasks import engine, store
from task_helpers import Clock, check_step, install_identity, reminder_step

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "shared/fixtures/task-contract.json"
CONFIG = store.CONFIG

def device_label(ref): return ref["displayName"] + (" (removed)" if ref["removed"] else "")
def indicators(task):
    """The reference for the indicator lines every client renders (design §8)."""
    approval = task["approval"]
    decided = approval and approval["decision"] in ("granted", "rejected")
    return {
        "label": CONFIG["statusLabels"][task["status"]],
        "origin": "Started on " + device_label(task["originDevice"]) + (" (this device)" if task["originDevice"]["current"] else ""),
        "focus": ("Continuing on " + device_label(task["focusDevice"]) + (" · online" if task["focusDevice"]["online"] else "")) if task["focusDevice"] else None,
        "approval": (("Approved on " if approval["decision"] == "granted" else "Rejected on ") + device_label(approval["decidedByDevice"])) if decided else None,
        "steps": [{"id": s["id"], "status": s["status"], "reminderId": (s.get("result") or {}).get("reminderId")} for s in task["steps"]],
    }

class Recorder:
    def __init__(self, client):
        self.client, self.steps, self.devices = client, [], {}
        self.counter = itertools.count(1)
    def uid(self): return str(UUID(int=next(self.counter)))
    def call(self, name, who, method, path, body=None, headers=None, expect=None):
        send = {"x-orbit-device": self.devices[who]["credential"]} if who in self.devices else {}
        send = {**send, **(headers or {})}
        reply = self.client.request(method, path, json=body, headers={"X-Test-User": "bob" if who == "bob" else "alice", **send})
        data = reply.json()
        if isinstance(data, dict) and "credential" in data:
            data = {**data, "credential": "<deviceId>.<secret>"}
        step = {"name": name, "device": who, "request": {"method": method, "path": path, **({"body": body} if body is not None else {})}, "status": reply.status_code, "response": data}
        task = data.get("task") if isinstance(data, dict) else None
        if task:
            step["expect"] = indicators(task)
        self.steps.append(step)
        if expect is not None:
            assert reply.status_code == expect, (name, reply.text)
        return reply
    def register(self, who, platform, name):
        installation = self.uid()
        reply = self.client.post("/api/devices/register", headers={"X-Test-User": "bob" if who == "bob" else "alice"}, json={"installationId": installation, "platform": platform, "displayName": name})
        self.devices[who] = {"credential": reply.json()["credential"], "id": reply.json()["device"]["id"]}
        data = {**reply.json(), "credential": "<deviceId>.<secret>"}
        self.steps.append({"name": f"register {who}", "device": None, "request": {"method": "POST", "path": "/api/devices/register", "body": {"installationId": installation, "platform": platform, "displayName": name}}, "status": reply.status_code, "response": data})
    def command(self, name, who, type, task_id, revision, payload=None, source="user", command_id=None, expect=None):
        body = {"commandId": command_id or self.uid(), "taskId": task_id, "type": type, "expectedRevision": revision, "payload": payload or {}, "source": source}
        return self.call(name, who, "POST", "/api/tasks/commands", body, expect=expect), body

def build(monkeypatch, client):
    clock = Clock()
    monkeypatch.setattr(store, "clock", clock)
    rec = Recorder(client)
    monkeypatch.setattr(engine, "uuid4", rec.uid)
    monkeypatch.setattr(devices_module, "uuid4", rec.uid)
    install_identity()
    rec.register("web", "web", "Chrome on Mac")
    rec.register("phone", "android", "Android phone")
    rec.register("mac", "macos", "Mac (Orbit)")
    rec.register("bob", "web", "Bob browser")
    rec.call("list devices", "web", "GET", "/api/devices", expect=200)
    task_id = rec.uid()
    plan = {"title": "Friday trip", "summary": "Pack and remind", "steps": [check_step("Pack charger"), reminder_step("Thursday 8 pm", hours=48), reminder_step("Friday 7 am", hours=72, zone="America/New_York")]}
    reply, _ = rec.command("create", "web", "create", task_id, 0, plan, expect=200)
    task = reply.json()["task"]
    reply, _ = rec.command("create again", "web", "create", task_id, 0, plan)
    reply, submit_body = rec.command("submit", "web", "submit", task_id, task["revision"], source="assistant", expect=200)
    task = reply.json()["task"]
    rec.command("submit replayed", "web", "submit", task_id, task["revision"] - 1, source="assistant", command_id=submit_body["commandId"], expect=200)
    rec.command("command id reused", "web", "cancel", task_id, task["revision"], command_id=submit_body["commandId"], expect=409)
    rec.call("get from phone", "phone", "GET", f"/api/tasks/{task_id}", expect=200)
    rec.command("assistant cannot approve", "web", "approve", task_id, task["revision"], {"digest": task["approval"]["digest"]}, source="assistant", expect=403)
    old = task
    reply, _ = rec.command("phone ticks a step", "phone", "set_step", task_id, task["revision"], {"stepId": task["steps"][0]["id"], "done": True}, expect=200)
    task = reply.json()["task"]
    rec.command("stale approval", "web", "approve", task_id, old["revision"], {"digest": old["approval"]["digest"]}, expect=409)
    rec.command("revision conflict", "web", "cancel", task_id, old["revision"], expect=409)
    reply, _ = rec.command("mac takes focus", "mac", "focus", task_id, task["revision"], expect=200)
    task = reply.json()["task"]
    reply, _ = rec.command("reject", "phone", "reject", task_id, task["revision"], {"reason": "Wrong time"}, expect=200)
    task = reply.json()["task"]
    reply, _ = rec.command("submit again", "web", "submit", task_id, task["revision"], expect=200)
    task = reply.json()["task"]
    reply, _ = rec.command("approve", "phone", "approve", task_id, task["revision"], {"digest": task["approval"]["digest"]}, expect=200)
    task = reply.json()["task"]
    task = rec.call("list active", "mac", "GET", "/api/tasks", expect=200).json()["items"][0]
    rec.command("terminal task rejects commands", "mac", "focus", task_id, task["revision"], expect=409)
    rec.call("events", "mac", "GET", f"/api/tasks/{task_id}/events?after=0&limit=5", expect=200)
    # a busy task: the executor is interrupted after one reminder
    busy_id = rec.uid()
    reply, _ = rec.command("create busy", "web", "create", busy_id, 0, {"title": "Two reminders", "steps": [reminder_step("a", hours=24), reminder_step("b", hours=26)]}, expect=200)
    sub, _ = rec.command("submit busy", "web", "submit", busy_id, reply.json()["task"]["revision"], expect=200)
    pending = sub.json()["task"]
    store.EXEC_HOOK = lambda applied: (_ for _ in ()).throw(RuntimeError("process killed"))
    try:
        with pytest.raises(RuntimeError):
            rec.command("approve interrupted", "web", "approve", busy_id, pending["revision"], {"digest": pending["approval"]["digest"]})
    finally:
        store.EXEC_HOOK = None
    rec.steps.pop()  # the interrupted request has no response to record
    rec.command("command while applying", "phone", "cancel", busy_id, pending["revision"] + 1, expect=409)
    rec.call("read resumes execution", "phone", "GET", f"/api/tasks/{busy_id}", expect=200)
    # a failed step and a locked step
    attention_id = rec.uid()
    reply, _ = rec.command("create two reminders", "web", "create", attention_id, 0, {"title": "Conflict", "steps": [reminder_step("first", hours=24), reminder_step("second", hours=26)]}, expect=200)
    created = reply.json()["task"]
    with store.database() as db:
        taken = store.load(db, "alice", attention_id)["steps"][1]["detail"]["reminderId"]
    client.post("/api/reminders/operations", headers={"X-Test-User": "alice"}, json={"operationId": rec.uid(), "id": taken, "action": "create", "expectedRevision": 0, "title": "Taken", "dueAt": "2026-12-01T09:00:00+00:00", "timezone": "UTC"})
    sub, _ = rec.command("submit conflict", "web", "submit", attention_id, created["revision"], expect=200)
    reply, _ = rec.command("approve conflict", "web", "approve", attention_id, sub.json()["task"]["revision"], {"digest": sub.json()["task"]["approval"]["digest"]}, expect=200)
    attention = reply.json()["task"]
    rec.command("changing a succeeded step", "web", "revise", attention_id, attention["revision"], {"title": "Conflict", "steps": [{"id": attention["steps"][0]["id"], "kind": "reminder.create", "title": "renamed", "dueAt": attention["steps"][0]["detail"]["dueAt"], "timezone": "UTC"}]}, expect=422)
    rec.command("invalid plan", "web", "revise", attention_id, attention["revision"], {"title": "x", "steps": []}, expect=422)
    rec.call("body that fails schema validation", "web", "POST", "/api/tasks/commands", {"commandId": rec.uid(), "taskId": attention_id, "type": "create", "expectedRevision": 4, "payload": {}, "source": "user"}, expect=422)
    # expiry
    expiring = rec.uid()
    reply, _ = rec.command("create expiring", "web", "create", expiring, 0, {"title": "Soon", "steps": [reminder_step("x")]}, expect=200)
    sub, _ = rec.command("submit expiring", "web", "submit", expiring, reply.json()["task"]["revision"], expect=200)
    clock = store.clock
    clock.advance(hours=25)
    rec.command("approve after expiry", "phone", "approve", expiring, sub.json()["task"]["revision"], {"digest": sub.json()["task"]["approval"]["digest"]}, expect=409)
    rec.call("expired task", "phone", "GET", f"/api/tasks/{expiring}", expect=200)
    # isolation and device errors
    rec.call("another account", "bob", "GET", f"/api/tasks/{task_id}", expect=404)
    rec.call("missing task", "web", "GET", f"/api/tasks/{rec.uid()}", expect=404)
    rec.call("unregistered device", "web", "GET", "/api/tasks", headers={"x-orbit-device": "nope.nope"}, expect=401)
    rec.call("revoke the mac", "web", "POST", f"/api/devices/{rec.devices['mac']['id']}/revoke", expect=200)
    rec.call("revoked device", "mac", "GET", "/api/tasks", expect=403)
    rec.call("removed device in a task", "web", "GET", f"/api/tasks/{task_id}", expect=200)
    rec.call("revoke this device", "phone", "POST", "/api/devices/current/revoke", expect=200)
    return {"description": "Recorded by backend/tests/test_task_contract.py. Requests carry the device name in `device`; clients map that to their own registered credential.",
            "labels": CONFIG["statusLabels"], "steps": rec.steps}

def test_contract_fixture_matches_the_backend(monkeypatch, tmp_path):
    with TestClient(app) as client:
        fixture = build(monkeypatch, client)
    app.dependency_overrides.clear()
    codes = {step["response"]["detail"]["code"] for step in fixture["steps"] if isinstance(step["response"], dict) and isinstance(step["response"].get("detail"), dict)}
    assert codes >= set(CONFIG["errorCodes"]), sorted(set(CONFIG["errorCodes"]) - codes)
    assert {step["request"]["body"]["type"] for step in fixture["steps"] if step["request"]["path"] == "/api/tasks/commands"} >= set(CONFIG["commandTypes"])
    text = json.dumps(fixture, indent=1, ensure_ascii=False) + "\n"
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1":
        FIXTURE.write_text(text)
    assert FIXTURE.exists(), "Run once with ORBIT_UPDATE_FIXTURES=1 to create the fixture."
    assert json.loads(FIXTURE.read_text()) == json.loads(text), "The backend's responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
