"""Stateful property test for cross-device tasks (design §9, invariants I1-I6)."""
import copy
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, settings, strategies as st
from hypothesis.stateful import Bundle, RuleBasedStateMachine, consumes, invariant, precondition, rule
from orbit.main import app
from orbit.tasks import store
from task_helpers import Clock, Device, install_identity

ROOT = Path(__file__).resolve().parents[2]
TRANSITIONS = json.loads((ROOT / "shared/fixtures/task-transitions.json").read_text())
PAIRS = {(row["from"], row["to"]) for row in TRANSITIONS["allowed"] if row["from"]}
PAIRS |= {("awaiting_approval", final) for final in ("in_progress", "completed", "needs_attention")}  # approve then executor in one call
PAIRS |= {("awaiting_approval", "draft"), ("awaiting_approval", "cancelled")}
ZONES = sorted({row["zone"] for row in json.loads((ROOT / "shared/fixtures/timezones.json").read_text())["valid"]})
TERMINAL = {"completed", "cancelled", "expired"}
TITLE = st.text(alphabet="abcdefghij klm", min_size=1, max_size=12).filter(lambda text: text.strip())
BASE = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)

step_strategy = st.one_of(
    st.builds(lambda title: {"kind": "checklist", "title": title}, TITLE),
    st.builds(lambda title, hours, zone: {"kind": "reminder.create", "title": title, "dueAt": (BASE + timedelta(hours=hours)).isoformat(), "timezone": zone},
              TITLE, st.integers(1, 500), st.sampled_from(ZONES)))
plan_strategy = st.builds(lambda title, steps: {"title": title, "summary": "", "steps": steps}, TITLE, st.lists(step_strategy, min_size=1, max_size=12).filter(lambda steps: sum(s["kind"] != "checklist" for s in steps) <= 10))

class TaskMachine(RuleBasedStateMachine):
    tasks = Bundle("tasks")
    sent = Bundle("sent")

    def __init__(self):
        super().__init__()
        self.dir = tempfile.TemporaryDirectory()
        self.saved_env = os.environ.get("ORBIT_DB_PATH")
        os.environ["ORBIT_DB_PATH"] = str(Path(self.dir.name) / "orbit.sqlite3")
        self.clock = Clock()
        self.saved_clock = store.clock
        store.clock = self.clock
        install_identity()
        self.client = TestClient(app)
        self.alice = [Device(self.client, "alice", name=f"Device {n}") for n in range(3)]
        self.bob = Device(self.client, "bob", name="Bob")
        self.reader = Device(self.client, "alice", name="Reader")  # never revoked, so reads always work
        self.task_ids = []
        self.seen = {}       # task id -> last observed (revision, status)
        self.locked = {}     # step id -> frozen content of succeeded steps
        self.done_steps = {}  # step id -> title of done checklist steps
        self.reopened = set()
        self.frozen = {}     # terminal task id -> (revision, status)

    def teardown(self):
        store.EXEC_HOOK = None
        store.clock = self.saved_clock
        app.dependency_overrides.clear()
        if self.saved_env is None:
            os.environ.pop("ORBIT_DB_PATH", None)
        else:
            os.environ["ORBIT_DB_PATH"] = self.saved_env
        self.dir.cleanup()

    # ---- helpers ----
    def fetch(self, task_id):
        with store.database() as db:
            task = store.load(db, "alice", task_id)
            return store.checkpoint(db, "alice", task, None) if task else None
    def device(self, index): return self.alice[index % len(self.alice)]
    def command(self, device, type, task_id, revision, payload, source="user", command_id=None):
        before = self.fetch(task_id)
        body = {"commandId": command_id or str(uuid4()), "taskId": task_id, "type": type, "expectedRevision": revision, "payload": payload, "source": source}
        try:
            reply = device.post("/api/tasks/commands", json=body)
        except RuntimeError:
            reply = None  # a simulated crash
        after = self.fetch(task_id)
        if reply is not None and before and before["status"] == "executing" and not reply.json().get("replayed", False):
            assert reply.status_code != 200, "I6: no command is accepted while executing"
            if reply.status_code == 409:
                assert reply.json()["detail"]["code"] in ("task_busy", "command_reused")
        if reply is not None and reply.status_code == 200 and not reply.json()["replayed"]:
            self.check_accepted(type, before, after, reply.json(), payload)
        return body, reply

    def check_accepted(self, type, before, after, response, payload):
        if type == "create":
            assert after["revision"] == 1 and before is None
            return
        # I1: one revision per accepted command, plus one per executed step after an approval.
        applied = sum(e["type"] in ("step.succeeded", "step.failed") for e in response["events"])
        assert after["revision"] > before["revision"]
        # lazy expiry may add one revision before the command is evaluated, but an accepted command never skips more than that
        assert after["revision"] <= before["revision"] + 2 + applied
        if type == "approve":
            # I2: only the digest and revision of the pending approval can be executed
            assert before["status"] == "awaiting_approval" and payload["digest"] == before["approval"]["digest"]

    # ---- rules ----
    @rule(target=tasks, index=st.integers(0, 5), plan=plan_strategy)
    def create(self, index, plan):
        task_id = str(uuid4())
        body, reply = self.command(self.device(index), "create", task_id, 0, plan)
        if reply is not None and reply.status_code == 200:
            self.task_ids.append(task_id)
            return task_id
        return task_id

    @rule(task=tasks, index=st.integers(0, 5), plan=plan_strategy, stale=st.booleans())
    def revise(self, task, index, plan, stale):
        current = self.fetch(task)
        if current is None: return
        steps = plan["steps"]
        if not stale and current["status"] == "needs_attention":  # keep what succeeded by ID, as a client does
            steps = [{"id": s["id"], "kind": s["kind"], "title": s["title"], **({"dueAt": s["detail"]["dueAt"], "timezone": s["detail"]["timezone"]} if s["kind"] != "checklist" else {})} for s in current["steps"]] + steps[:3]
            steps = steps[:12]
        self.command(self.device(index), "revise", task, current["revision"] - (1 if stale else 0), {**plan, "steps": steps}, source=("assistant" if index % 2 else "user"))

    @rule(task=tasks, index=st.integers(0, 5))
    def submit(self, task, index):
        current = self.fetch(task)
        if current: self.command(self.device(index), "submit", task, current["revision"], {}, source="assistant" if index % 2 else "user")

    @rule(task=tasks, index=st.integers(0, 5), pick=st.integers(0, 11), done=st.booleans())
    def set_step(self, task, index, pick, done):
        current = self.fetch(task)
        if not current: return
        step = current["steps"][pick % len(current["steps"])]
        body, reply = self.command(self.device(index), "set_step", task, current["revision"], {"stepId": step["id"], "done": done})
        if reply is not None and reply.status_code == 200 and not done:
            self.reopened.add(step["id"])

    @rule(task=tasks, index=st.integers(0, 5), source=st.sampled_from(["user", "assistant"]))
    def focus(self, task, index, source):
        current = self.fetch(task)
        if current: self.command(self.device(index), "focus", task, current["revision"], {}, source=source)

    @rule(task=tasks, index=st.integers(0, 5), source=st.sampled_from(["user", "assistant"]))
    def cancel(self, task, index, source):
        current = self.fetch(task)
        if current: self.command(self.device(index), "cancel", task, current["revision"], {}, source=source)

    @rule(task=tasks, index=st.integers(0, 5), stale_digest=st.booleans(), stale_revision=st.booleans(), source=st.sampled_from(["user", "user", "assistant"]))
    def approve(self, task, index, stale_digest, stale_revision, source):
        current = self.fetch(task)
        if not current: return
        digest = ("f" * 64) if stale_digest or not current["approval"] else current["approval"]["digest"]
        body, reply = self.command(self.device(index), "approve", task, max(1, current["revision"] - (1 if stale_revision else 0)), {"digest": digest}, source=source)
        if reply is not None and reply.status_code == 200 and not reply.json()["replayed"]:
            assert source == "user" and not stale_digest and not stale_revision and current["status"] == "awaiting_approval"
        if reply is not None and reply.status_code == 200 and not reply.json()["replayed"]:
            assert self.fetch(task)["status"] in ("in_progress", "completed", "needs_attention")

    @rule(task=tasks, index=st.integers(0, 5))
    def reject(self, task, index):
        current = self.fetch(task)
        if current: self.command(self.device(index), "reject", task, current["revision"], {"reason": "no"})

    @rule(task=tasks, index=st.integers(0, 5), after=st.integers(1, 4))
    def approve_then_crash(self, task, index, after):
        current = self.fetch(task)
        if not current or current["status"] != "awaiting_approval": return
        def crash(applied):
            if applied >= after:
                raise RuntimeError("simulated crash")
        store.EXEC_HOOK = crash
        try:
            self.command(self.device(index), "approve", task, current["revision"], {"digest": current["approval"]["digest"]})
        finally:
            store.EXEC_HOOK = None

    @rule(task=tasks)
    def resume(self, task):
        assert self.reader.get(f"/api/tasks/{task}").status_code in (200, 404)  # a read resumes an interrupted execution

    @rule(hours=st.integers(0, 30))
    def advance_clock(self, hours):
        self.clock.advance(hours=hours, minutes=hours % 7)

    @rule(index=st.integers(0, 5))
    def revoke_a_device(self, index):
        target = self.device(index)
        helper = next((d for d in self.alice if d is not target), None)
        reply = self.client.get("/api/devices", headers=target.headers)
        if reply.status_code == 200:
            self.client.post("/api/devices/current/revoke", headers=target.headers)

    @rule(index=st.integers(0, 5))
    def sign_in_again(self, index): self.device(index).register()

    @rule(task=tasks)
    def bob_probes(self, task):
        assert self.bob.get(f"/api/tasks/{task}").status_code == 404
        assert self.bob.get(f"/api/tasks/{task}/events").status_code == 404
        reply = self.bob.send("cancel", task, 1)
        assert reply.status_code == 404 and "current" not in reply.json()["detail"]
        assert self.bob.get("/api/tasks").json()["items"] == []

    @rule(target=sent, task=tasks, index=st.integers(0, 5))
    def send_and_record(self, task, index):
        """A cancelled-or-not command that is later replayed."""
        current = self.fetch(task)
        if not current: return None
        body, reply = self.command(self.device(index), "focus", task, current["revision"], {})
        return (self.device(index), body, reply.json() if reply is not None and reply.status_code == 200 else None)

    @rule(entry=sent)
    def replay(self, entry):
        if entry is None: return
        device, body, original = entry
        if original is None: return
        reply = device.post("/api/tasks/commands", json=body)
        if reply.status_code in (401, 403): return  # the device was revoked or re-registered since
        assert reply.status_code == 200 and reply.json()["replayed"] is True
        assert {**reply.json(), "replayed": None} == {**original, "replayed": None}, "a replay returns the original response"

    @rule(entry=sent)
    def reuse_command_id(self, entry):
        if entry is None: return
        device, body, original = entry
        if original is None: return
        other = copy.deepcopy(body)
        other["source"] = "assistant" if body["source"] == "user" else "user"
        reply = device.post("/api/tasks/commands", json=other)
        if reply.status_code in (401, 403): return
        assert reply.status_code == 409 and reply.json()["detail"]["code"] == "command_reused"

    # ---- invariants ----
    @invariant()
    def invariants(self):
        with store.database() as db:
            rows = [r["id"] for r in db.execute("SELECT id FROM tasks WHERE uid='alice'")]
            created = {r["id"] for r in db.execute("SELECT id FROM reminders WHERE uid='alice'")}
            operations = db.execute("SELECT COUNT(*) FROM reminder_operations WHERE uid='alice'").fetchone()[0]
            seqs = {tid: [r["seq"] for r in db.execute("SELECT seq FROM task_events WHERE uid='alice' AND task_id=? ORDER BY seq", (tid,))] for tid in rows}
        succeeded_ids, all_steps = [], set()
        for task_id in rows:
            task = self.fetch(task_id)
            # I1 revision and sequence numbers
            assert seqs[task_id] == list(range(1, task["lastEventSeq"] + 1))
            last = self.seen.get(task_id)
            if last:
                assert task["revision"] >= last[0]
                if task["revision"] == last[0]:
                    assert task["status"] == last[1]
                else:
                    assert (last[1], task["status"]) in PAIRS or last[1] == task["status"] or (last[1], task["status"]) in {("executing", "in_progress"), ("executing", "completed"), ("executing", "needs_attention"), ("draft", "awaiting_approval")}, f"{last[1]} -> {task['status']} is not in the transition table"
            self.seen[task_id] = (task["revision"], task["status"])
            # I5 terminal states are frozen
            if task_id in self.frozen:
                assert self.frozen[task_id] == (task["revision"], task["status"])
            elif task["status"] in TERMINAL:
                self.frozen[task_id] = (task["revision"], task["status"])
            for step in task["steps"]:
                # I4 succeeded steps never change; done steps change only by reopening
                if step["status"] == "succeeded":
                    frozen = (step["title"], json.dumps(step["detail"], sort_keys=True), json.dumps(step["result"], sort_keys=True))
                    assert self.locked.setdefault(step["id"], frozen) == frozen
                    succeeded_ids.append(step["detail"]["reminderId"])
                elif step["id"] in self.locked:
                    raise AssertionError("a succeeded step reverted")
                if step["status"] == "done":
                    self.done_steps[step["id"]] = step["title"]
                elif step["id"] in self.done_steps and step["status"] == "planned":
                    assert step["id"] in self.reopened
            all_steps |= {s["id"] for s in task["steps"]}
            # nothing awaiting approval is still applying and a finished task has no open consequential step
            if task["status"] in ("completed", "in_progress", "needs_attention"):
                assert all(s["status"] not in ("applying", "awaiting_approval") for s in task["steps"])
        # I3 reminders exist exactly for succeeded steps, once each
        assert len(succeeded_ids) == len(set(succeeded_ids))
        assert created == set(succeeded_ids)
        assert operations == len(succeeded_ids)
        assert set(self.locked) <= all_steps  # succeeded steps are never removed

# CI can raise the effort: ORBIT_PROPERTY_EXAMPLES=200 ORBIT_PROPERTY_STEPS=40. ORBIT_PROPERTY_DERANDOMIZE=1 reproduces a failure.
TaskMachine.TestCase.settings = settings(max_examples=int(os.getenv("ORBIT_PROPERTY_EXAMPLES", 60)), stateful_step_count=int(os.getenv("ORBIT_PROPERTY_STEPS", 30)),
    deadline=None, derandomize=os.getenv("ORBIT_PROPERTY_DERANDOMIZE") == "1", suppress_health_check=list(HealthCheck))
TestTaskMachine = TaskMachine.TestCase
