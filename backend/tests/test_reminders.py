from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import json
import re
import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient
import pytest

from orbit.accounts import Account, current_account
from orbit.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORBIT_DB_PATH", str(tmp_path / "reminders.sqlite3"))
    def identity(request: Request):
        return Account(uid=request.headers.get("X-Test-User", "alice"), email="test@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def creation(**changes):
    return {"operationId": str(uuid4()), "id": str(uuid4()), "action": "create", "expectedRevision": 0,
            "title": "Pay rent", "dueAt": "2026-12-01T09:00:00+05:30", "timezone": "Asia/Kolkata", **changes}


def change(item, action, **changes):
    return {"operationId": str(uuid4()), "id": item["id"], "action": action, "expectedRevision": item["revision"], **changes}


def test_create_persists_normalized_due_and_retry_is_idempotent(client):
    command = creation()
    first = client.post("/api/reminders/operations", json=command)
    assert first.status_code == 200
    item = first.json()["reminder"]
    assert item["dueAt"] == "2026-12-01T03:30:00.000Z"
    assert item["timezone"] == "Asia/Kolkata"
    assert item["revision"] == item["dueVersion"] == 1
    assert client.post("/api/reminders/operations", json=command).json() == first.json()
    assert client.get("/api/reminders").json()["items"] == [item]
    assert first.headers["cache-control"] == "no-store"


def test_other_account_cannot_list_or_change_reminder(client):
    item = client.post("/api/reminders/operations", json=creation()).json()["reminder"]
    assert client.get("/api/reminders", headers={"X-Test-User": "bob"}).json()["items"] == []
    assert client.post("/api/reminders/operations", headers={"X-Test-User": "bob"}, json=change(item, "complete")).status_code == 404
    assert client.get("/api/reminders").json()["items"][0]["status"] == "pending"


def test_edit_snooze_complete_cancel_and_reopen(client):
    item = client.post("/api/reminders/operations", json=creation()).json()["reminder"]
    def apply(action, **fields):
        nonlocal item
        result = client.post("/api/reminders/operations", json=change(item, action, **fields))
        assert result.status_code == 200
        item = result.json()["reminder"]
    apply("edit", title="Pay the rent")
    assert item["dueVersion"] == 1
    apply("snooze", dueAt="2026-12-01T04:00:00Z")
    assert item["dueVersion"] == 2
    apply("complete")
    assert item["status"] == "completed"
    assert client.post("/api/reminders/operations", json=change(item, "edit", title="Other")).status_code == 409
    apply("reopen")
    assert item["dueVersion"] == 3 and item["status"] == "pending"
    apply("cancel")
    assert item["status"] == "cancelled"


def test_conflict_returns_latest_without_overwriting(client):
    item = client.post("/api/reminders/operations", json=creation()).json()["reminder"]
    fresh = client.post("/api/reminders/operations", json=change(item, "edit", title="Changed elsewhere")).json()["reminder"]
    result = client.post("/api/reminders/operations", json=change(item, "complete"))
    assert result.status_code == 409
    assert result.json()["detail"]["current"] == fresh
    assert client.get("/api/reminders").json()["items"][0] == fresh


def test_same_operation_id_cannot_change_meaning(client):
    command = creation()
    assert client.post("/api/reminders/operations", json=command).status_code == 200
    assert client.post("/api/reminders/operations", json={**command, "title": "Different"}).status_code == 409


@pytest.mark.parametrize("changes", [{"dueAt": "2026-12-01T09:00"}, {"timezone": "not/a/timezone"}, {"title": " "}, {"uid": "bob"}, {"expectedRevision": 1}])
def test_invalid_or_owner_supplied_fields_are_rejected(client, changes):
    assert client.post("/api/reminders/operations", json=creation(**changes)).status_code == 422


def test_offline_create_that_is_now_overdue_can_still_sync(client):
    result = client.post("/api/reminders/operations", json=creation(dueAt="2020-01-01T09:00:00Z"))
    assert result.status_code == 200


def test_pages_do_not_drop_records(client):
    items = [client.post("/api/reminders/operations", json=creation()).json()["reminder"] for _ in range(3)]
    first = client.get("/api/reminders?limit=2").json()
    second = client.get("/api/reminders", params={"after": first["nextCursor"], "limit": 2}).json()
    assert {item["id"] for item in first["items"] + second["items"]} == {item["id"] for item in items}
    assert second["nextCursor"] is None


def test_concurrent_edits_have_one_winner(client):
    item = client.post("/api/reminders/operations", json=creation()).json()["reminder"]
    def edit(title):
        return client.post("/api/reminders/operations", json=change(item, "edit", title=title)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["One", "Two"])) == [200, 409]


def test_legacy_timestamp_migration_preserves_instants_receipts_and_versions(client, monkeypatch):
    import os
    command = creation(dueAt="2026-12-01T09:00:00.123456+05:30")
    original = client.post("/api/reminders/operations", json=command).json()["reminder"]
    legacy = {**original, "dueAt": "2026-12-01T03:30:00.123456+00:00", "createdAt": "2026-11-16T08:00:00+00:00", "updatedAt": "2026-11-16T08:00:00.765432+00:00"}
    with sqlite3.connect(os.environ["ORBIT_DB_PATH"]) as db:
        db.execute("DELETE FROM orbit_migrations")
        db.execute("UPDATE reminders SET due_at=?,created_at=?,updated_at=? WHERE id=?", (legacy["dueAt"], legacy["createdAt"], legacy["updatedAt"], original["id"]))
        db.execute("UPDATE reminder_operations SET response=? WHERE operation_id=?", (json.dumps({"reminder": legacy}), command["operationId"]))
    current = client.get("/api/reminders").json()["items"][0]
    assert current["dueAt"] == "2026-12-01T03:30:00.123Z"
    assert current["revision"] == current["dueVersion"] == 1
    assert current["timezone"] == "Asia/Kolkata"
    assert client.post("/api/reminders/operations", json=command).json()["reminder"] == current
    # The legacy fingerprint still accepts the same instant in a different offset.
    assert client.post("/api/reminders/operations", json={**command, "dueAt": "2026-12-01T03:30:00.123456Z"}).status_code == 200
    with sqlite3.connect(os.environ["ORBIT_DB_PATH"]) as db:
        values = db.execute("SELECT due_at,created_at,updated_at FROM reminders").fetchone()
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", value) for value in values)


def test_equivalent_due_format_does_not_rearm_alert(client):
    item = client.post("/api/reminders/operations", json=creation()).json()["reminder"]
    result = client.post("/api/reminders/operations", json=change(item, "edit", dueAt="2026-12-01T03:30:00Z")).json()["reminder"]
    assert result["dueVersion"] == item["dueVersion"]
