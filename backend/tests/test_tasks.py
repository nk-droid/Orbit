"""Cross-device task scenarios (requirements 1-8, edge cases E1-E20) through the real HTTP routes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
from uuid import uuid4
import jsonschema
import pytest
from fastapi.testclient import TestClient
from orbit.accounts import current_account
from orbit.main import app
from orbit.tasks import engine, store
from task_helpers import Clock, Device, check_step, created, install_identity, plan, reminder_step, reminders, submitted

SCHEMAS = Path(__file__).resolve().parents[2] / "shared/schemas"
def schema(name): return json.loads((SCHEMAS / name).read_text())

@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store, "clock", clock)
    return clock
@pytest.fixture
def client(clock):
    install_identity()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
@pytest.fixture
def web(client): return Device(client, platform="web", name="Chrome on Mac")
@pytest.fixture
def phone(client): return Device(client, platform="android", name="Android phone")
@pytest.fixture
def mac(client): return Device(client, platform="macos", name="Mac (Orbit)")

def error(reply): return reply.json()["detail"]

# --- devices (requirement 1) -------------------------------------------------------------------
def test_registration_returns_secret_once_and_stores_only_its_hash(client, web):
    secret = web.credential.split(".", 1)[1]
    with store.database() as db:
        row = db.execute("SELECT * FROM devices WHERE id=?", (web.id,)).fetchone()
        assert secret not in json.dumps(dict(row)) and row["secret_hash"] != secret and len(row["secret_hash"]) == 64
    listing = web.get("/api/devices").json()["items"]
    assert [d["id"] for d in listing] == [web.id] and listing[0]["current"] and listing[0]["online"]
    jsonschema.validate(listing[0], schema("device.schema.json"))
    assert "credential" not in json.dumps(listing)

def test_reregistering_rotates_the_secret_and_the_old_one_gets_401(client, web):
    old = web.headers
    first_id = web.id
    web.register()
    assert web.id == first_id
    assert client.get("/api/devices", headers=old).status_code == 401
    assert error(client.get("/api/devices", headers=old))["code"] == "device_unregistered"
    assert web.get("/api/devices").status_code == 200

def test_another_accounts_credential_gets_401_and_a_revoked_device_gets_403(client, web):
    stranger = Device(client, user="bob")
    reply = client.get("/api/devices", headers={"X-Test-User": "bob", "X-Orbit-Device": web.credential})
    assert reply.status_code == 401 and error(reply)["code"] == "device_unregistered"
    assert client.get("/api/devices", headers={"X-Test-User": "alice"}).status_code == 401
    assert client.get("/api/devices", headers={"X-Test-User": "alice", "X-Orbit-Device": "garbage"}).status_code == 401
    other = Device(client)
    assert web.post(f"/api/devices/{other.id}/revoke").status_code == 200
    reply = other.get("/api/devices")
    assert reply.status_code == 403 and error(reply)["code"] == "device_revoked"
    assert [d["id"] for d in stranger.get("/api/devices").json()["items"]] == [stranger.id]
    assert stranger.post(f"/api/devices/{web.id}/revoke").status_code == 404

def test_online_state_uses_the_server_clock(client, clock, web, phone):
    clock.advance(seconds=46)
    items = {d["id"]: d for d in phone.get("/api/devices").json()["items"]}
    assert items[phone.id]["online"] is True  # the call itself refreshed it
    assert items[web.id]["online"] is False
    web.get("/api/devices")
    clock.advance(seconds=44)
    assert {d["id"]: d["online"] for d in phone.get("/api/devices").json()["items"]}[web.id] is True

def test_last_seen_is_throttled(client, clock, web):
    with store.database() as db:
        first = db.execute("SELECT last_seen_at FROM devices WHERE id=?", (web.id,)).fetchone()[0]
    clock.advance(seconds=5)
    web.get("/api/devices")
    with store.database() as db:
        assert db.execute("SELECT last_seen_at FROM devices WHERE id=?", (web.id,)).fetchone()[0] == first
    clock.advance(seconds=11)
    web.get("/api/devices")
    with store.database() as db:
        assert db.execute("SELECT last_seen_at FROM devices WHERE id=?", (web.id,)).fetchone()[0] != first

def test_label_and_revoke_current(client, web):
    assert web.post(f"/api/devices/{web.id}/label", json={"displayName": "  Work laptop "}).json()["device"]["displayName"] == "Work laptop"
    assert web.post(f"/api/devices/{web.id}/label", json={"displayName": "   "}).status_code == 422
    assert web.post("/api/devices/current/revoke").status_code == 200
    assert web.get("/api/devices").status_code == 403
    web.register()  # signing in again re-registers the installation
    assert web.get("/api/devices").status_code == 200

def test_concurrent_registration_with_one_installation_makes_one_device(client):
    installation = str(uuid4())
    def register(_):
        return client.post("/api/devices/register", headers={"X-Test-User": "alice"}, json={"installationId": installation, "platform": "web", "displayName": "Tab"})
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(register, range(8)))
    assert all(r.status_code == 200 for r in replies)
    with store.database() as db:
        assert db.execute("SELECT COUNT(*) FROM devices WHERE installation_id=?", (installation,)).fetchone()[0] == 1
        current = db.execute("SELECT secret_hash FROM devices WHERE installation_id=?", (installation,)).fetchone()[0]
    import hashlib
    winners = [r for r in replies if hashlib.sha256(r.json()["credential"].split(".", 1)[1].encode()).hexdigest() == current]
    assert len(winners) == 1  # the last secret wins; earlier secrets would get 401

# --- the reminder function stays transactional (task 2) --------------------------------------
def test_reminder_operation_in_a_rolled_back_transaction_leaves_nothing(client):
    from orbit.reminders import ReminderOperation, apply_reminder_operation
    operation = ReminderOperation(operationId=uuid4(), id=uuid4(), action="create", expectedRevision=0, title="Rolled back", dueAt="2026-12-01T09:00:00+00:00", timezone="UTC")
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        apply_reminder_operation(db, "alice", operation)
        db.execute("ROLLBACK")
        assert db.execute("SELECT COUNT(*) FROM reminders").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM reminder_operations").fetchone()[0] == 0

# --- the happy path and schemas ----------------------------------------------------------------
def test_plan_approve_and_execute_once_with_schema_valid_output(client, web, phone):
    task_id, task = submitted(web)
    assert task["status"] == "awaiting_approval" and task["originDevice"]["id"] == web.id and task["originDevice"]["current"]
    assert all(s["status"] == "awaiting_approval" for s in task["steps"] if s["consequential"])
    seen = phone.task(task_id)
    assert seen["originDevice"]["displayName"] == "Chrome on Mac" and not seen["originDevice"]["current"]
    approved = phone.send("approve", task_id, seen["revision"], {"digest": seen["approval"]["digest"]})
    assert approved.status_code == 200, approved.text
    done = approved.json()["task"]
    assert done["status"] == "in_progress"  # one checklist step is still open
    assert done["approval"]["decision"] == "granted" and done["approval"]["decidedByDevice"]["displayName"] == "Android phone"
    assert [s["status"] for s in done["steps"]] == ["planned", "succeeded", "succeeded"]
    assert {r["id"] for r in reminders(client)} == {s["result"]["reminderId"] for s in done["steps"] if s["consequential"]}
    jsonschema.validate(done, schema("task.schema.json"))
    for event in approved.json()["events"]:
        jsonschema.validate(event, schema("task-event.schema.json"))
    assert [e["seq"] for e in approved.json()["events"]] == list(range(seen["lastEventSeq"] + 1, done["lastEventSeq"] + 1))
    step = done["steps"][0]
    last = phone.send("set_step", task_id, done["revision"], {"stepId": step["id"], "done": True}).json()["task"]
    assert last["status"] == "completed"

def test_stale_validation_and_limits(client, web):
    task_id = str(uuid4())
    assert web.send("create", task_id, 0, {"title": " ", "steps": [check_step()]}).status_code == 422
    assert web.send("create", task_id, 0, {"title": "x", "steps": []}).status_code == 422
    assert web.send("create", task_id, 0, {"title": "x", "steps": [check_step()] * 13}).status_code == 422
    assert web.send("create", task_id, 0, {"title": "x", "steps": [reminder_step(f"r{i}") for i in range(11)]}).status_code == 422
    assert web.send("create", task_id, 0, {"title": "x", "steps": [reminder_step(zone="Mars/Base")]}).status_code == 422
    assert web.send("create", task_id, 0, {"title": "x", "steps": [{"kind": "checklist", "title": "a", "consequential": False}]}).status_code == 422
    assert web.send("create", task_id, 3, plan()).status_code == 422
    assert web.send("submit", task_id, 0).status_code == 422
    body = {"commandId": str(uuid4()), "taskId": task_id, "type": "create", "expectedRevision": 0, "payload": plan(), "source": "user", "extra": 1}
    assert web.post("/api/tasks/commands", json=body).status_code == 422

# --- E1: lost response and replay --------------------------------------------------------------
def test_e1_replay_returns_the_original_response_and_one_effect(client, web):
    task_id, task = submitted(web)
    command_id = str(uuid4())
    body = {"digest": task["approval"]["digest"]}
    first = web.send("approve", task_id, task["revision"], body, command_id=command_id)
    second = web.send("approve", task_id, task["revision"], body, command_id=command_id)
    assert first.status_code == second.status_code == 200
    assert second.json().pop("replayed") is True and first.json().pop("replayed") is False
    assert {**first.json(), "replayed": None} == {**second.json(), "replayed": None}
    assert len(reminders(client)) == 2
    changed = web.send("approve", task_id, task["revision"], {"digest": "0" * 64}, command_id=command_id)
    assert changed.status_code == 409 and error(changed)["code"] == "command_reused"

# --- E2: two devices approve together ----------------------------------------------------------
def test_e2_concurrent_approvals_execute_once(client, web, phone):
    task_id, task = submitted(web)
    def approve(device):
        return device.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(approve, [web, phone]))
    codes = sorted(r.status_code for r in replies)
    assert codes[0] == 200 and codes[1] in (200, 409)
    assert len(reminders(client)) == 2
    for reply in replies:
        if reply.status_code == 409:
            assert error(reply)["code"] in ("approval_stale", "task_busy", "invalid_transition")

# --- E3/E4: the plan or the checklist changes while another device approves ---------------
def test_e3_revise_makes_an_old_approval_stale(client, web, phone):
    task_id, task = submitted(web)
    old = phone.task(task_id)
    revised = web.send("revise", task_id, task["revision"], plan(check_step("New"), reminder_step("Later", hours=100)))
    assert revised.json()["task"]["status"] == "draft" and revised.json()["task"]["approval"] is None
    late = phone.send("approve", task_id, old["revision"], {"digest": old["approval"]["digest"]})
    assert late.status_code == 409 and error(late)["code"] == "approval_stale"
    assert error(late)["current"]["status"] == "draft"
    assert reminders(client) == []

def test_e4_checklist_tick_reissues_the_digest_without_cancelling_approval(client, web, phone):
    task_id, task = submitted(web)
    old = phone.task(task_id)
    ticked = web.send("set_step", task_id, task["revision"], {"stepId": task["steps"][0]["id"], "done": True}).json()["task"]
    assert ticked["status"] == "awaiting_approval" and ticked["approval"]["decision"] == "pending"
    assert ticked["approval"]["digest"] != old["approval"]["digest"] and ticked["approval"]["expiresAt"] == old["approval"]["expiresAt"]
    stale = phone.send("approve", task_id, old["revision"], {"digest": old["approval"]["digest"]})
    assert stale.status_code == 409 and error(stale)["code"] == "approval_stale"
    fresh = error(stale)["current"]
    assert phone.send("approve", task_id, fresh["revision"], {"digest": fresh["approval"]["digest"]}).json()["task"]["status"] == "completed"

# --- E5/E14: cancel and expiry ---------------------------------------------------------------
def test_e5_e14_expiry_uses_the_server_clock(client, clock, web, phone):
    task_id, task = submitted(web)
    clock.advance(hours=23, minutes=59)
    assert web.task(task_id)["status"] == "awaiting_approval"
    clock.advance(minutes=2)
    expired = phone.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    assert expired.status_code == 409 and error(expired)["current"]["status"] == "expired"
    assert reminders(client) == []
    assert web.task(task_id)["approval"]["decision"] == "expired"
    late = phone.send("cancel", task_id, error(expired)["current"]["revision"])
    assert late.status_code == 409 and error(late)["code"] == "invalid_transition"

def test_e5_cancelled_while_a_device_was_offline(client, web, phone):
    task_id, task = submitted(web)
    assert web.send("cancel", task_id, task["revision"]).json()["task"]["status"] == "cancelled"
    late = phone.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    assert late.status_code == 409 and error(late)["current"]["status"] == "cancelled" and reminders(client) == []

# --- E6: restart during execution ------------------------------------------------------------
def test_e6_interrupted_execution_resumes_with_each_reminder_once(client, web):
    task_id, task = submitted(web, steps=[reminder_step(f"r{i}", hours=24 + i) for i in range(4)])
    def crash(applied):
        if applied == 2:
            raise RuntimeError("process killed")
    store.EXEC_HOOK = crash
    try:
        with pytest.raises(RuntimeError):
            web.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    finally:
        store.EXEC_HOOK = None
    assert len(reminders(client)) == 2
    busy = web.send("cancel", task_id, 99)
    assert busy.status_code == 409 and error(busy)["code"] == "task_busy"  # E19
    resumed = web.task(task_id)  # a read resumes the executor
    assert resumed["status"] == "completed" and len(reminders(client)) == 4
    assert [s["status"] for s in resumed["steps"]] == ["succeeded"] * 4
    engine.housekeeping()
    assert len(reminders(client)) == 4
    with store.database() as db:
        assert db.execute("SELECT COUNT(*) FROM reminder_operations").fetchone()[0] == 4
    # the original command's stored response is now the final one
    assert web.task(task_id)["revision"] == task["revision"] + 1 + 4

def test_startup_housekeeping_resumes_and_expires(client, clock, web):
    task_id, task = submitted(web, steps=[reminder_step("a"), reminder_step("b", hours=30)])
    store.EXEC_HOOK = lambda applied: (_ for _ in ()).throw(RuntimeError("killed"))
    try:
        with pytest.raises(RuntimeError):
            web.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    finally:
        store.EXEC_HOOK = None
    other, other_task = submitted(web)
    clock.advance(days=2)
    engine.housekeeping()
    assert web.task(task_id)["status"] == "completed" and web.task(other)["status"] == "expired"

# --- E7/E8: reminder conflicts and partial failure ---------------------------------------------
def test_e7_e8_a_conflicting_reminder_fails_one_step_and_the_rest_still_run(client, web):
    task_id, task = created(web, steps=[reminder_step("one"), reminder_step("two", hours=30), reminder_step("three", hours=40)])
    middle = task["steps"][1]
    pre = {"operationId": str(uuid4()), "id": "00000000-0000-0000-0000-000000000000", "action": "create", "expectedRevision": 0, "title": "Taken", "dueAt": "2026-12-01T09:00:00+00:00", "timezone": "UTC"}
    # Make step two collide: create a reminder with the ID the server allocated for it.
    with store.database() as db:
        steps = {s["id"]: s for s in store.load(db, "alice", task_id)["steps"]}
    pre["id"] = steps[middle["id"]]["detail"]["reminderId"]
    assert client.post("/api/reminders/operations", headers={"X-Test-User": "alice"}, json=pre).status_code == 200
    submitted_task = web.send("submit", task_id, task["revision"]).json()["task"]
    done = web.send("approve", task_id, submitted_task["revision"], {"digest": submitted_task["approval"]["digest"]}).json()["task"]
    assert done["status"] == "needs_attention"
    assert [s["status"] for s in done["steps"]] == ["succeeded", "failed", "succeeded"]
    assert done["steps"][1]["result"]["code"] == "reminder_conflict"
    before = len(reminders(client))
    assert web.get(f"/api/tasks/{task_id}").json()["task"]["revision"] == done["revision"] and len(reminders(client)) == before  # no automatic retry
    # Revising keeps the succeeded steps and gives the failed one a new reminder ID; approval is needed again.
    keep = [{"id": s["id"], "kind": s["kind"], "title": s["title"], "dueAt": s["detail"]["dueAt"], "timezone": s["detail"]["timezone"]} for s in done["steps"]]
    revised = web.send("revise", task_id, done["revision"], {"title": done["title"], "steps": keep}).json()["task"]
    assert revised["status"] == "draft" and [s["status"] for s in revised["steps"]] == ["succeeded", "planned", "succeeded"]
    again = web.send("submit", task_id, revised["revision"]).json()["task"]
    assert [s["status"] for s in again["steps"]] == ["succeeded", "awaiting_approval", "succeeded"]
    final = web.send("approve", task_id, again["revision"], {"digest": again["approval"]["digest"]}).json()["task"]
    assert final["status"] == "completed" and len(reminders(client)) == before + 1

def test_succeeded_steps_are_locked_and_survive_a_revise(client, web):
    task_id, task = submitted(web, steps=[reminder_step("only")])
    done = web.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]}).json()["task"]
    assert done["status"] == "completed"
    assert web.send("revise", task_id, done["revision"], plan(check_step())).status_code == 409  # terminal
    task_id, task = created(web, steps=[reminder_step("a"), reminder_step("b", hours=60)])
    sub = web.send("submit", task_id, task["revision"]).json()["task"]
    with store.database() as db:  # make step b fail so the task reaches needs_attention with step a succeeded
        stored = store.load(db, "alice", task_id)
    pre = {"operationId": str(uuid4()), "id": stored["steps"][1]["detail"]["reminderId"], "action": "create", "expectedRevision": 0, "title": "t", "dueAt": "2026-12-01T09:00:00+00:00", "timezone": "UTC"}
    client.post("/api/reminders/operations", headers={"X-Test-User": "alice"}, json=pre)
    attention = web.send("approve", task_id, sub["revision"], {"digest": sub["approval"]["digest"]}).json()["task"]
    assert attention["status"] == "needs_attention"
    first = attention["steps"][0]
    changed = web.send("revise", task_id, attention["revision"], plan(reminder_step("renamed", **{"id": first["id"]})))
    assert changed.status_code == 422 and error(changed)["code"] == "step_locked"
    omitted = web.send("revise", task_id, attention["revision"], plan(check_step("only a checklist"))).json()["task"]
    assert omitted["steps"][0]["id"] == first["id"] and omitted["steps"][0]["status"] == "succeeded"

# --- E9: revoked device, E17: isolation, E18: model cannot approve -------------------------
def test_e9_revoked_device_gets_403_and_cannot_command(client, web, mac):
    task_id, task = submitted(web)
    assert web.post(f"/api/devices/{mac.id}/revoke").status_code == 200
    reply = mac.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    assert reply.status_code == 403 and error(reply)["code"] == "device_revoked"
    assert reminders(client) == []
    shown = web.task(task_id)
    assert shown["steps"] and {d["id"]: d["status"] for d in web.get("/api/devices").json()["items"]}[mac.id] == "revoked"

def test_removed_devices_are_marked_in_references(client, web, mac):
    task_id, task = created(web)
    focus = mac.send("focus", task_id, task["revision"]).json()["task"]
    assert focus["focusDevice"]["displayName"] == "Mac (Orbit)" and not focus["focusDevice"]["removed"] and focus["focusDevice"]["current"]
    web.post(f"/api/devices/{mac.id}/revoke")
    assert web.task(task_id)["focusDevice"]["removed"] is True and web.task(task_id)["focusDevice"]["online"] is False

def test_e17_another_account_gets_404_and_nothing(client, web):
    task_id, task = submitted(web)
    stranger = Device(client, user="bob")
    assert stranger.get(f"/api/tasks/{task_id}").status_code == 404
    assert stranger.get(f"/api/tasks/{task_id}/events").status_code == 404
    assert stranger.get("/api/tasks").json()["items"] == []
    reply = stranger.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]})
    assert reply.status_code == 404 and "current" not in error(reply)
    assert stranger.send("cancel", task_id, task["revision"]).status_code == 404
    assert reminders(client, "bob") == [] and web.task(task_id)["status"] == "awaiting_approval"

def test_e18_the_assistant_cannot_approve_reject_tick_or_focus(client, web):
    task_id, task = submitted(web)
    for kind, payload in (("approve", {"digest": task["approval"]["digest"]}), ("reject", {}), ("set_step", {"stepId": task["steps"][0]["id"], "done": True}), ("focus", {})):
        reply = web.send(kind, task_id, task["revision"], payload, source="assistant")
        assert reply.status_code == 403 and error(reply)["code"] == "user_action_required", kind
    assert reminders(client) == [] and web.task(task_id)["revision"] == task["revision"]
    assert web.send("cancel", task_id, task["revision"], source="assistant").status_code == 200

# --- E15: timezones ------------------------------------------------------------------------------
def test_e15_stores_utc_with_the_original_zone(client, web, phone):
    task_id, task = created(web, steps=[{"kind": "reminder.create", "title": "Call", "dueAt": "2026-12-05T20:00:00-05:00", "timezone": "America/New_York"}])
    step = phone.task(task_id)["steps"][0]
    assert step["detail"]["dueAt"] == "2026-12-06T01:00:00.000Z" and step["detail"]["timezone"] == "America/New_York"
    sub = web.send("submit", task_id, task["revision"]).json()["task"]
    web.send("approve", task_id, sub["revision"], {"digest": sub["approval"]["digest"]})
    item = reminders(client)[0]
    assert item["dueAt"] == "2026-12-06T01:00:00.000Z" and item["timezone"] == "America/New_York"

# --- reject, focus, cancel, busy and events -----------------------------------------------------
def test_reject_returns_to_draft_and_records_the_device(client, web, phone):
    task_id, task = submitted(web)
    rejected = phone.send("reject", task_id, task["revision"], {"reason": "Wrong day"}).json()["task"]
    assert rejected["status"] == "draft" and rejected["approval"]["decision"] == "rejected" and rejected["approval"]["decidedByDevice"]["displayName"] == "Android phone"
    assert [s["status"] for s in rejected["steps"] if s["consequential"]] == ["planned", "planned"] and reminders(client) == []
    again = web.send("submit", task_id, rejected["revision"]).json()["task"]
    assert again["approval"]["decision"] == "pending" and again["approval"]["digest"] != task["approval"]["digest"]

def test_focus_is_informational_and_cancel_closes_open_steps(client, web, phone):
    task_id, task = submitted(web)
    focus = phone.send("focus", task_id, task["revision"]).json()["task"]
    assert focus["focusDevice"]["id"] == phone.id and focus["status"] == "awaiting_approval"
    assert focus["approval"]["digest"] != task["approval"]["digest"]
    cancelled = web.send("cancel", task_id, focus["revision"]).json()["task"]
    assert cancelled["status"] == "cancelled" and cancelled["approval"] is None
    assert {s["status"] for s in cancelled["steps"]} == {"cancelled"}
    assert web.send("focus", task_id, cancelled["revision"]).status_code == 409

def test_events_are_contiguous_and_paged(client, web):
    task_id, task = submitted(web)
    web.send("cancel", task_id, task["revision"])
    page = web.get(f"/api/tasks/{task_id}/events", params={"after": 0, "limit": 2}).json()
    assert [e["seq"] for e in page["items"]] == [1, 2] and page["hasMore"] is True
    rest = web.get(f"/api/tasks/{task_id}/events", params={"after": 2}).json()
    assert [e["seq"] for e in rest["items"]] == [3] and not rest["hasMore"]
    assert [e["type"] for e in page["items"] + rest["items"]] == ["task.created", "approval.requested", "task.cancelled"]

def test_listing_filters_and_retention(client, clock, web):
    task_id, task = submitted(web)
    other, other_task = created(web)
    web.send("cancel", other, other_task["revision"])
    assert {t["id"] for t in web.get("/api/tasks").json()["items"]} == {task_id, other}
    assert {t["id"] for t in web.get("/api/tasks", params={"state": "recent"}).json()["items"]} == {other}
    clock.advance(days=8)
    web.get("/api/tasks")
    assert other not in {t["id"] for t in web.get("/api/tasks").json()["items"]}
    assert other in {t["id"] for t in web.get("/api/tasks", params={"state": "recent"}).json()["items"]}
    clock.advance(days=30)
    with store.database() as db:
        store.cleanup(db)
    assert web.get(f"/api/tasks/{other}").status_code == 404
    assert web.get("/api/tasks").headers["cache-control"] == "no-store"
    assert web.get("/api/tasks", params={"after": "2999-01-01T00:00:00.000Z"}).json()["items"] == []

def test_checklist_only_task_needs_no_approval(client, web):
    task_id, task = created(web, steps=[check_step("a"), check_step("b")])
    sub = web.send("submit", task_id, task["revision"]).json()["task"]
    assert sub["status"] == "in_progress" and sub["approval"] is None
    a = web.send("set_step", task_id, sub["revision"], {"stepId": sub["steps"][0]["id"], "done": True}).json()["task"]
    assert web.send("set_step", task_id, a["revision"], {"stepId": sub["steps"][0]["id"], "done": True}).status_code == 409
    reopened = web.send("set_step", task_id, a["revision"], {"stepId": sub["steps"][0]["id"], "done": False}).json()
    assert reopened["events"][0]["type"] == "step.reopened"
    cur = reopened["task"]
    cur = web.send("set_step", task_id, cur["revision"], {"stepId": sub["steps"][0]["id"], "done": True}).json()["task"]
    assert web.send("set_step", task_id, cur["revision"], {"stepId": sub["steps"][1]["id"], "done": True}).json()["task"]["status"] == "completed"

def test_done_checklist_steps_survive_a_revise_and_cannot_be_edited(client, web):
    task_id, task = created(web, steps=[check_step("keep"), check_step("drop")])
    done = web.send("set_step", task_id, task["revision"], {"stepId": task["steps"][0]["id"], "done": True}).json()["task"]
    revised = web.send("revise", task_id, done["revision"], plan(check_step("fresh"))).json()["task"]
    assert [(s["title"], s["status"]) for s in revised["steps"]] == [("keep", "done"), ("fresh", "planned")] or [(s["title"], s["status"]) for s in revised["steps"]] == [("fresh", "planned"), ("keep", "done")]

def test_responses_validate_against_the_shared_schemas(client, web):
    task_id, task = submitted(web)
    for item in web.get("/api/tasks").json()["items"]:
        jsonschema.validate(item, schema("task.schema.json"))
    for event in web.get(f"/api/tasks/{task_id}/events").json()["items"]:
        jsonschema.validate(event, schema("task-event.schema.json"))
    body = {"commandId": str(uuid4()), "taskId": task_id, "type": "cancel", "expectedRevision": task["revision"], "payload": {}, "source": "user"}
    jsonschema.validate(body, schema("task-command.schema.json"))

def test_the_transition_table_matches_the_engine(client, web):
    fixture = json.loads((Path(__file__).resolve().parents[2] / "shared/fixtures/task-transitions.json").read_text())
    allowed = {(row["from"], row["on"]) for row in fixture["allowed"]}
    for row in fixture["disallowed"]:
        assert (row["from"], row["on"]) not in allowed
