"""What deleting, expiry and private workflow values leave behind in the database file."""
import json
import os
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from orbit.main import app
from orbit.memory import store as memory_store
from orbit.tasks import store as task_store
from memory_helpers import KEY, Device, Speaker, detail, memories, remember, start, started, turn_on
from task_helpers import Clock, install_identity
from test_workflows import EMAIL, NAME, advance, approve, approve_waiting, browse, client, data_key, fake, get, post, record_form_session, run, save  # noqa: F401 (fixtures)

SECRET = "I hid the blue notebook in the attic"


def rows():
    """Every stored value, with sealed ones opened."""
    db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
    box = Fernet(os.environ["ORBIT_DATA_KEY"].encode()) if os.getenv("ORBIT_DATA_KEY") else None
    try:
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for row in db.execute(f'SELECT * FROM "{table}"'):
                for value in row:
                    if isinstance(value, str):
                        if box and value.startswith("gAAAA"):
                            value = box.decrypt(value.encode()).decode()
                        yield table, value
    finally:
        db.close()


def tables_with(text):
    return sorted({table for table, value in rows() if text in value})


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(task_store, "clock", clock)
    return clock


@pytest.fixture
def api(clock, monkeypatch):
    monkeypatch.setenv("ORBIT_DATA_KEY", KEY)
    install_identity()
    with TestClient(app) as api:
        yield api
    app.dependency_overrides.clear()


@pytest.fixture
def phone(api):
    return Device(api, platform="android", name="Android Pixel")


@pytest.fixture
def mac(api):
    return Device(api, platform="macos", name="Mac (Studio)")


def continued(phone, mac):
    turn_on(phone)
    conversation = started(phone)["conversation"]["id"]
    Speaker(phone, conversation).say(("user", SECRET), ("orbit", "Noted."))
    phone.post(f"/api/conversations/{conversation}/pause")
    operation = str(uuid4())
    reply = start(mac, conversation, operation)
    assert reply.status_code == 200 and SECRET in json.dumps(reply.json())
    return conversation, operation, reply.json()


# ----- memory ----------------------------------------------------------------------------------------------------
def test_every_memory_connection_uses_secure_delete(phone):
    for connection in (memory_store.database, memory_store.transaction):
        with connection() as db:
            assert db.execute("PRAGMA secure_delete").fetchone()[0] == 1, connection.__name__


def test_forgetting_a_conversation_leaves_no_copy(phone, mac):
    conversation, _, _ = continued(phone, mac)
    db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
    sealed = [row[0] for row in db.execute("SELECT text_enc FROM conversation_turns")]
    db.close()
    assert tables_with(SECRET) == ["conversation_turns"], "continuing must not store a second copy"
    assert phone.post(f"/api/conversations/{conversation}/forget").json()["forgotten"]
    assert tables_with(SECRET) == []
    raw = b"".join(path.read_bytes() for path in Path(os.environ["ORBIT_DB_PATH"]).parent.glob("orbit.sqlite3*"))
    assert sealed and not any(value.encode() in raw for value in sealed), "the sealed text is still in the file"


def test_deleting_memories_leaves_no_copy(phone):
    turn_on(phone)
    remember(phone, SECRET, by="user")
    assert set(tables_with(SECRET)) == {"memories", "memory_versions"}
    phone.post("/api/memory/delete-all")
    assert tables_with(SECRET) == []


def test_a_retry_rebuilds_the_result_and_fails_once_it_is_deleted(phone, mac):
    conversation, operation, first = continued(phone, mac)
    again = start(mac, conversation, operation).json()
    assert again["replay"] == first["replay"] and again["conversation"]["id"] == conversation
    phone.post(f"/api/conversations/{conversation}/forget")
    assert detail(start(mac, conversation, operation))["code"] == "not_continuable"
    saved = str(uuid4())
    remember(phone, "I like tea", by="user", operation=saved)
    phone.post("/api/memory/delete-all")
    assert remember(phone, "I like tea", by="user", operation=saved).status_code == 404 and memories(phone) == []


def test_expired_conversations_are_deleted_without_any_request(phone, mac, clock):
    continued(phone, mac)
    clock.advance(hours=25)
    memory_store.housekeeping_all()
    assert tables_with(SECRET) == []
    with memory_store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM memory_operation_refs").fetchone()[0] == 0


def test_startup_deletes_what_expired_while_orbit_was_off_and_drops_old_copies(clock, monkeypatch):
    monkeypatch.setenv("ORBIT_DATA_KEY", KEY)
    install_identity()
    try:
        with TestClient(app) as api:
            continued(Device(api, platform="android", name="Android Pixel"), Device(api, platform="macos", name="Mac (Studio)"))
        db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
        db.execute("CREATE TABLE IF NOT EXISTS memory_operations (uid TEXT, operation_id TEXT, request_hash TEXT, response TEXT)")
        db.execute("INSERT INTO memory_operations VALUES ('alice','old','x',?)", (Fernet(KEY.encode()).encrypt(SECRET.encode()).decode(),))
        db.commit(); db.close()
        clock.advance(hours=25)
        with TestClient(app):
            pass
        assert tables_with(SECRET) == []
    finally:
        app.dependency_overrides.clear()


# ----- private workflow values -----------------------------------------------------------------------------------
def forget_recording():
    """The recorded session is the user's own typing; only what a run writes is checked here."""
    db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
    db.execute("DELETE FROM browser_actions"); db.commit(); db.close()


def unsealed_tables_with(text):
    db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
    try:
        return sorted({table for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                       for row in db.execute(f'SELECT * FROM "{table}"') if any(isinstance(value, str) and text in value for value in row)})
    finally:
        db.close()


def form_run(client, fake):
    record_form_session(client, fake)
    save(client, post(client, "/api/workflows/drafts", {"name": "Apply to form"})["id"])
    browse(client, operation="close")
    forget_recording()
    return run(client, "apply to form")


def test_a_run_never_stores_private_values_in_browser_actions(client, fake):
    view = form_run(client, fake)
    batch = get(client, f"/api/browser/batches/{view['waiting']['batch']}")
    assert {NAME, EMAIL} <= {action["text"] for action in batch["actions"]}, "the review shows what will be typed"
    prompts = [action["approvalPrompt"] for action in batch["actions"]]
    assert not any(NAME in prompt or EMAIL in prompt for prompt in prompts), "the spoken question doesn't"
    assert "browser_actions" not in unsealed_tables_with(NAME) + unsealed_tables_with(EMAIL)
    approve_waiting(client, view)
    typed = [args["text"] for name, args in fake.calls if name == "browser_type"]
    assert typed[-3:-1] == [NAME, EMAIL]
    assert "browser_actions" not in unsealed_tables_with(NAME) + unsealed_tables_with(EMAIL)
    from orbit.browser import store
    assert store.HELD == {}, "values are dropped once typed"
    after = get(client, f"/api/browser/batches/{view['waiting']['batch']}")
    assert NAME not in json.dumps(after) and "«private»" in [action["text"] for action in after["actions"]]


def test_rejected_private_values_are_dropped(client, fake):
    from orbit.browser import store
    view = form_run(client, fake)
    assert len(store.HELD) == 2
    post(client, f"/api/browser/batches/{view['waiting']['batch']}/reject")
    assert store.HELD == {} and "browser_actions" not in unsealed_tables_with(NAME)


def test_a_lost_private_value_types_nothing(client, fake):
    from orbit.browser import store
    view = form_run(client, fake)
    batch = get(client, f"/api/browser/batches/{view['waiting']['batch']}")
    before = len([1 for name, _ in fake.calls if name == "browser_type"])
    store.HELD.clear()
    action = next(item for item in batch["actions"] if item["text"] == NAME)
    assert approve(client, action)["status"] == "failed"
    assert len([1 for name, _ in fake.calls if name == "browser_type"]) == before


def test_two_private_reviews_of_the_same_value_have_different_digests(client, fake):
    first = form_run(client, fake)
    one = get(client, f"/api/browser/batches/{first['waiting']['batch']}")["actions"][0]
    post(client, f"/api/workflows/runs/{first['id']}/cancel")
    two = get(client, f"/api/browser/batches/{run(client, 'apply to form')['waiting']['batch']}")["actions"][0]
    assert one["element"] == two["element"] and one["digest"] != two["digest"]


def test_startup_clears_private_text_stored_by_earlier_versions(client, fake):
    from orbit.browser import store
    form_run(client, fake)
    db = sqlite3.connect(os.environ["ORBIT_DB_PATH"])
    db.execute("UPDATE browser_actions SET text=?, private=0, workflow_run='old'", (NAME,)); db.commit(); db.close()
    store.recover_after_restart()
    assert "browser_actions" not in unsealed_tables_with(NAME)
