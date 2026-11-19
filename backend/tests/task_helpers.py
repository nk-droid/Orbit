"""Shared helpers for the task tests: registered devices, command senders and a controllable clock."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from fastapi import Request
from fastapi.testclient import TestClient
from orbit.accounts import Account, current_account
from orbit.main import app
from orbit.tasks import store

class Clock:
    def __init__(self, start=None):
        self.now = start or datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
    def __call__(self): return self.now
    def advance(self, **kwargs): self.now += timedelta(**kwargs)

def install_identity():
    def identity(request: Request):
        return Account(uid=request.headers.get("X-Test-User", "alice"), email="test@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity

class Device:
    def __init__(self, client: TestClient, user="alice", platform="web", name="Chrome on Mac", installation=None):
        self.client, self.user, self.installation = client, user, installation or str(uuid4())
        self.platform, self.name = platform, name
        self.register()
    def register(self):
        reply = self.client.post("/api/devices/register", headers={"X-Test-User": self.user}, json={"installationId": self.installation, "platform": self.platform, "displayName": self.name})
        assert reply.status_code == 200, reply.text
        self.id, self.credential = reply.json()["device"]["id"], reply.json()["credential"]
        return reply.json()
    @property
    def headers(self): return {"X-Test-User": self.user, "X-Orbit-Device": self.credential}
    def post(self, path, **kwargs): return self.client.post(path, headers=self.headers, **kwargs)
    def get(self, path, **kwargs): return self.client.get(path, headers=self.headers, **kwargs)
    def send(self, type, task_id, revision, payload=None, source="user", command_id=None):
        body = {"commandId": command_id or str(uuid4()), "taskId": task_id, "type": type, "expectedRevision": revision, "payload": payload or {}, "source": source}
        return self.post("/api/tasks/commands", json=body)
    def task(self, task_id):
        reply = self.get(f"/api/tasks/{task_id}")
        assert reply.status_code == 200, reply.text
        return reply.json()["task"]

def reminder_step(title="Pack", hours=48, zone="Asia/Kolkata", **extra):
    due = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc) + timedelta(hours=hours)
    return {"kind": "reminder.create", "title": title, "dueAt": due.isoformat(), "timezone": zone, **extra}
def check_step(title="Charger", **extra): return {"kind": "checklist", "title": title, **extra}
def plan(*steps, title="Friday trip", summary=""):
    return {"title": title, "summary": summary, "steps": list(steps) or [check_step(), reminder_step("Thu 8pm"), reminder_step("Fri 7am", hours=72)]}

def created(device, steps=None, **kwargs):
    task_id = str(uuid4())
    reply = device.send("create", task_id, 0, plan(*(steps or [])) if steps is not None else plan(), **kwargs)
    assert reply.status_code == 200, reply.text
    return task_id, reply.json()["task"]
def submitted(device, steps=None):
    task_id, task = created(device, steps)
    reply = device.send("submit", task_id, task["revision"])
    assert reply.status_code == 200, reply.text
    return task_id, reply.json()["task"]
def reminders(client, user="alice"):
    return client.get("/api/reminders", headers={"X-Test-User": user}).json()["items"]
