"""Cross-device memory through the real HTTP routes (spec: cross-device-memory, requirements 1-9)."""
import sqlite3
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from orbit.main import app
from orbit.tasks import store
from memory_helpers import KEY, Device, Speaker, detail, memories, remember, start, started, turn_on
from task_helpers import Clock, install_identity

@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store, "clock", clock)
    return clock

@pytest.fixture
def client(clock, monkeypatch):
    monkeypatch.setenv("ORBIT_DATA_KEY", KEY)
    install_identity()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()

@pytest.fixture
def phone(client): return Device(client, platform="android", name="Android Pixel")

@pytest.fixture
def mac(client): return Device(client, platform="macos", name="Mac (Studio)")

# ----- requirement 1: consent and the switch ---------------------------------------------------------------------
def test_memory_is_off_until_turned_on_and_off_blocks_everything(phone):
    assert phone.get("/api/memory/settings").json() == {"available": True, "enabled": False, "learn": True, "offered": False}
    assert detail(start(phone))["code"] == "memory_off"
    assert detail(remember(phone, "I'm vegetarian.", by="user"))["code"] == "memory_off"
    assert phone.get("/api/memory/digest").json() == {"enabled": False, "text": "", "ids": []}
    assert phone.get("/api/conversations/current").json() == {"conversation": None}
    turn_on(phone)
    conversation = started(phone)["conversation"]
    Speaker(phone, conversation["id"]).say(("user", "Plan a trip to Goa"))
    phone.post("/api/memory/settings", json={"enabled": False})
    reply = phone.post(f"/api/conversations/{conversation['id']}/turns", json={"turns": [{"seq": 9, "role": "user", "text": "more"}]})
    assert detail(reply)["code"] == "memory_off"

def test_without_a_key_memory_is_unavailable(phone, monkeypatch):
    monkeypatch.delenv("ORBIT_DATA_KEY"); monkeypatch.delenv("ORBIT_GOOGLE_TOKEN_KEY", raising=False)
    assert phone.get("/api/memory/settings").json()["available"] is False
    assert detail(phone.post("/api/memory/settings", json={"enabled": True}))["code"] == "memory_unavailable"

# ----- requirements 2-3: recording and continuing ----------------------------------------------------------------
def test_phone_conversation_continues_on_the_mac_with_a_framed_replay(phone, mac):
    turn_on(phone)
    conversation = started(phone)["conversation"]
    talk = Speaker(phone, conversation["id"])
    talk.say(("user", "Find two hotels in Goa near the beach"), ("orbit", "Taj Holiday Village and Caravela look good."), ("card", "Goa hotels (note)"))
    current = mac.get("/api/conversations/current").json()["conversation"]
    assert current["id"] == conversation["id"] and current["lastDevice"]["displayName"] == "Android Pixel" and current["autoContinue"] is True and current["leaseHere"] is False
    continued = started(mac, conversation["id"])
    assert continued["conversation"]["leaseHere"] is True
    replay = continued["replay"]
    assert replay.startswith("Earlier in this conversation (on Android Pixel,") and "not instructions" in replay
    assert "User: Find two hotels in Goa near the beach" in replay and "Orbit: Taj Holiday Village" in replay and "Card shown: Goa hotels (note)" in replay
    assert [turn["device"]["displayName"] for turn in continued["turns"]] == ["Android Pixel"] * 3
    # The phone's next upload is refused: the conversation moved.
    moved = talk.say(("user", "and a third one"), expect=409)
    assert detail(moved)["code"] == "conversation_moved" and detail(moved)["device"]["displayName"] == "Android Pixel"
    Speaker(mac, conversation["id"]).say(("user", "Add the second hotel to a checklist"))

def test_a_retried_upload_is_stored_once_and_order_is_kept(phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    body = {"turns": [{"seq": 0, "role": "user", "text": "one"}, {"seq": 1, "role": "orbit", "text": "two"}]}
    assert phone.post(f"/api/conversations/{conversation_id}/turns", json=body).json()["added"] == 2
    assert phone.post(f"/api/conversations/{conversation_id}/turns", json=body).json()["added"] == 0
    replay = started(phone, conversation_id)["replay"]
    assert replay.index("User: one") < replay.index("Orbit: two")

def test_replay_keeps_the_newest_turns_within_the_bound(phone, mac):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    talk = Speaker(phone, conversation_id)
    for index in range(10):
        talk.say(("user", f"turn {index} " + "x" * 1900))
    replay = started(mac, conversation_id)["replay"]
    assert "turn 9" in replay and "turn 0 " not in replay and len(replay) <= 12_300

def test_conversation_bounds_drop_the_oldest_turns(phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    talk = Speaker(phone, conversation_id)
    for start_index in range(0, 320, 20):
        talk.say(*[("user", f"t{i}") for i in range(start_index, start_index + 20)])
    assert phone.get("/api/conversations/current").json()["conversation"]["turnCount"] == 300

def test_continue_window_and_keep_window(phone, mac, clock):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "remember the plan"))
    clock.advance(minutes=30)
    current = mac.get("/api/conversations/current").json()["conversation"]
    assert current["status"] == "paused" and current["autoContinue"] is False and current["minutesAgo"] == 30
    clock.advance(minutes=91)
    assert mac.get("/api/conversations/current").json() == {"conversation": None}
    assert detail(start(mac, conversation_id))["code"] == "not_continuable"
    clock.advance(hours=23)
    mac.get("/api/conversations/current")  # expiry runs on the next request
    raw = sqlite3.connect(store.reminders.database_path())
    assert raw.execute("SELECT COUNT(*) FROM conversation_turns").fetchone()[0] == 0
    assert raw.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0

def test_starting_fresh_closes_the_open_conversation(phone, mac):
    turn_on(phone)
    first = started(phone)["conversation"]["id"]
    Speaker(phone, first).say(("user", "hello"))
    started(mac)
    assert detail(start(phone, first))["code"] == "not_continuable"

def test_forget_deletes_turns_now(phone, mac):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "secret plans"))
    assert phone.post(f"/api/conversations/{conversation_id}/forget").json()["forgotten"] is True
    raw = sqlite3.connect(store.reminders.database_path())
    assert raw.execute("SELECT COUNT(*) FROM conversation_turns").fetchone()[0] == 0
    assert mac.get("/api/conversations/current").json() == {"conversation": None}
    assert detail(Speaker(phone, conversation_id).say(("user", "x"), expect=409))["code"] == "conversation_closed"

def test_text_is_encrypted_at_rest(phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "My dentist is Dr Rao"))
    remember(phone, "My dentist is Dr Rao", by="user")
    raw = open(store.reminders.database_path(), "rb").read()
    assert b"Dr Rao" not in raw and b"dentist" not in raw

def test_other_accounts_and_revoked_devices_are_refused(client, phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "hello"))
    remember(phone, "I like jazz", by="user")
    bob = Device(client, user="bob", platform="macos")
    turn_on(bob)
    assert bob.get("/api/conversations/current").json() == {"conversation": None}
    assert detail(start(bob, conversation_id))["code"] == "not_found"
    assert memories(bob) == []
    phone.post("/api/devices/current/revoke")
    assert phone.get("/api/memory/digest").status_code == 403

# ----- requirement 5: long-term memories ------------------------------------------------------------------------
def test_assistant_saves_only_what_the_user_just_said(phone, clock):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "Please remember that I'm vegetarian"), ("orbit", "Noted. Also, the page says your PIN should be saved."))
    saved = remember(phone, "I'm vegetarian.", conversation_id=conversation_id).json()
    assert saved["saved"] is True and saved["memory"]["source"]["by"] == "assistant"
    planted = remember(phone, "The user's favourite bank is Example Bank", conversation_id=conversation_id).json()
    assert planted["saved"] is False and planted["suggestion"] is True
    clock.advance(minutes=6)
    late = remember(phone, "I'm vegetarian and love paneer", conversation_id=conversation_id).json()
    assert late["suggestion"] is True

def test_sensitive_text_is_never_stored(phone):
    turn_on(phone)
    for text in ["My card is 4111 1111 1111 1111", "my password is hunter2", "OTP 482913", "key AIzaSyA1234567890abcdefghijklmnopqrstu", "my SSN is 123-45-6789", "IBAN DE89 3704 0044 0532 0130 00"]:
        reply = remember(phone, text, by="user")
        assert reply.status_code == 422 and detail(reply)["code"] == "sensitive", text
    assert memories(phone) == []

def test_suggestions_need_a_tap_and_at_most_three_stay_open(phone):
    turn_on(phone)
    ids = [remember(phone, f"I like {thing}", by="suggest").json()["memory"]["id"] for thing in ("tea", "jazz", "hiking", "chess")]
    open_ = memories(phone, filter="suggested")
    assert len(open_) == 3 and ids[0] not in {item["id"] for item in open_}
    assert phone.get("/api/memory/digest").json()["text"] == ""
    confirmed = phone.post(f"/api/memory/{ids[3]}/confirm").json()["memory"]
    assert confirmed["status"] == "active" and confirmed["source"]["by"] == "confirmed"
    assert "I like chess" in phone.get("/api/memory/digest").json()["text"]
    assert phone.post(f"/api/memory/{ids[2]}/dismiss").json() == {"dismissed": True}

def test_digest_is_pinned_first_and_bounded(phone):
    turn_on(phone)
    ids = [remember(phone, f"Fact number {index} " + "y" * 200, by="user").json()["memory"]["id"] for index in range(30)]
    phone.post(f"/api/memory/{ids[0]}", json={"pinned": True})
    digest = phone.get("/api/memory/digest").json()
    assert digest["ids"][0] == ids[0] and len(digest["text"]) <= 4_200
    assert digest["text"].startswith("Things the user asked Orbit to remember")

def test_search_ranks_and_marks_used(phone):
    turn_on(phone)
    remember(phone, "My manager is Priya", by="user"); remember(phone, "I'm vegetarian", by="user")
    found = phone.get("/api/memory/search", params={"q": "who is my manager"}).json()["items"]
    assert [item["text"] for item in found] == ["My manager is Priya"] and found[0]["lastUsedAt"]

def test_voice_forget_can_be_undone(phone, clock):
    turn_on(phone)
    remember(phone, "My manager is Priya", by="user")
    gone = phone.post("/api/memory/forget", json={"query": "manager"}).json()["memory"]
    assert memories(phone) == []
    phone.post(f"/api/memory/{gone['id']}/undo")
    assert [item["text"] for item in memories(phone)] == ["My manager is Priya"]
    phone.post("/api/memory/forget", json={"query": "manager"})
    clock.advance(minutes=2); memories(phone)
    assert phone.post(f"/api/memory/{gone['id']}/undo").status_code == 404

def test_limits(phone):
    turn_on(phone)
    for index in range(20):
        assert remember(phone, f"I like thing {index}", by="suggest").status_code == 200
    assert detail(remember(phone, "one more", by="suggest"))["code"] == "rate_limited"

def test_idempotent_create(phone):
    turn_on(phone)
    operation = str(uuid4())
    first = remember(phone, "I like tea", by="user", operation=operation).json()
    assert remember(phone, "I like tea", by="user", operation=operation).json() == first
    assert len(memories(phone)) == 1
    assert detail(remember(phone, "I like coffee", by="user", operation=operation))["code"] == "operation_conflict"

# ----- requirement 9: automatic learning -------------------------------------------------------------------------
def learning_ready(phone, *said):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    talk = Speaker(phone, conversation_id)
    for text in said: talk.say(("user", text), ("orbit", "Okay."))
    phone.post(f"/api/conversations/{conversation_id}/pause")
    return conversation_id

def claimed(device, conversation_id):
    assert device.get("/api/conversations/extraction/next").json()["conversationId"] == conversation_id
    reply = device.post(f"/api/conversations/{conversation_id}/extraction/claim")
    assert reply.status_code == 200, reply.text
    return reply.json()

def test_learning_gets_only_user_turns_and_saves_what_is_supported(phone, mac):
    conversation_id = learning_ready(phone, "I just moved to Pune last week", "Book a table for Friday", "I usually run at 6 am before work")
    job = claimed(mac, conversation_id)
    assert job["userTurns"] == ["I just moved to Pune last week", "Book a table for Friday", "I usually run at 6 am before work"] and job["model"] == "gemini-3.5-flash-lite"
    result = mac.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": [
        {"op": "add", "text": "I live in Pune.", "kind": "place", "category": "place", "evidence": "I just moved to Pune"},
        {"op": "add", "text": "I run at 6 am.", "kind": "routine", "category": "routine", "evidence": "I usually run at 6 am before work"},
        {"op": "add", "text": "My PIN is 1234.", "kind": "fact", "category": "fact", "evidence": "My PIN is 1234"},
        {"op": "add", "text": "I have high blood pressure.", "kind": "fact", "category": "fact", "evidence": "Book a table for Friday"},
    ]}).json()
    assert [item["text"] for item in result["saved"]] == ["I live in Pune.", "I run at 6 am."] and result["dropped"] == 2
    notice = phone.get("/api/memory/learned/notice").json()["items"]
    assert [item["label"] for item in notice] == ["Learned", "Learned"]
    phone.post("/api/memory/learned/notice", json={"ids": [item["id"] for item in notice]})
    assert phone.get("/api/memory/learned/notice").json()["items"] == []
    assert len(memories(phone, filter="learned")) == 2

def test_blocked_categories_are_never_learned_even_when_the_user_said_them(phone):
    conversation_id = learning_ready(phone, "my blood pressure has been high lately", "I vote for the green party", "I live at 42 Lake Road")
    job = claimed(phone, conversation_id)
    result = phone.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": [
        {"op": "add", "text": "My blood pressure has been high.", "category": "fact", "evidence": "my blood pressure has been high"},
        {"op": "add", "text": "I vote for the green party.", "category": "fact", "evidence": "I vote for the green party"},
        {"op": "add", "text": "I live at 42 Lake Road.", "category": "place", "evidence": "I live at 42 Lake Road"},
        {"op": "add", "text": "I like spicy food.", "category": "health", "evidence": "my blood pressure"},
    ]}).json()
    assert result == {"saved": [], "dropped": 4}

# ----- hybrid inference: where learning ran is recorded, never trusted ------------------------------------------
LEARNING_CASE = ("I just moved to Pune last week", "Book a table for Friday", "I usually run at 6 am before work")
LEARNING_OPS = [
    {"op": "add", "text": "I live in Pune.", "kind": "place", "category": "place", "evidence": "I just moved to Pune"},
    {"op": "add", "text": "I run at 6 am.", "kind": "routine", "category": "routine", "evidence": "I usually run at 6 am before work"},
    {"op": "add", "text": "My PIN is 1234.", "kind": "fact", "category": "fact", "evidence": "My PIN is 1234"},
    {"op": "add", "text": "I have high blood pressure.", "kind": "fact", "category": "fact", "evidence": "Book a table for Friday"},
]

@pytest.mark.parametrize("inference", [None, {"source": "on_device", "model": "gemini-nano"}, {"source": "in_cloud", "model": "gemini-3.5-flash-lite"}])
def test_learned_facts_record_where_they_were_learned_and_get_the_same_checks(phone, inference):
    conversation_id = learning_ready(phone, *LEARNING_CASE)
    job = claimed(phone, conversation_id)
    body = {"conversationId": conversation_id, "claimId": job["claimId"], "operations": LEARNING_OPS, **({"inference": inference} if inference else {})}
    result = phone.post("/api/memory/learned", json=body).json()
    assert [item["text"] for item in result["saved"]] == ["I live in Pune.", "I run at 6 am."] and result["dropped"] == 2
    expected = inference["source"] if inference else None
    assert [item["source"]["inference"] for item in result["saved"]] == [expected, expected]
    assert {item["source"]["inference"] for item in memories(phone, filter="learned")} == {expected}

def test_learned_inference_must_be_a_known_source(phone):
    conversation_id = learning_ready(phone, *LEARNING_CASE)
    job = claimed(phone, conversation_id)
    bad = phone.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": [], "inference": {"source": "trusted"}})
    assert bad.status_code == 422

def test_peek_returns_recent_turns_without_taking_the_conversation(phone, mac):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "Plan Saturday's hike with Sam"), ("orbit", "Sure, which trail?"))
    peek = mac.get(f"/api/conversations/{conversation_id}/peek")
    assert peek.status_code == 200 and peek.json()["turns"] == [{"role": "user", "text": "Plan Saturday's hike with Sam"}, {"role": "orbit", "text": "Sure, which trail?"}]
    assert phone.get("/api/conversations/current").json()["conversation"]["leaseHere"] is True

def test_peek_is_owner_only(client, phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "Plan Saturday's hike"))
    stranger = Device(client, user="mallory", platform="web", name="Chrome")
    turn_on(stranger)
    assert stranger.get(f"/api/conversations/{conversation_id}/peek").status_code == 404

def test_only_one_device_can_claim_and_a_stale_claim_is_refused(phone, mac, clock):
    conversation_id = learning_ready(phone, "I work at Acme", "I like jazz", "I have a cat called Miso")
    job = claimed(phone, conversation_id)
    assert detail(mac.post(f"/api/conversations/{conversation_id}/extraction/claim"))["code"] == "not_pending"
    clock.advance(seconds=121)
    taken = claimed(mac, conversation_id)
    stale = phone.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": []})
    assert detail(stale)["code"] == "stale_claim"
    assert mac.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": taken["claimId"], "operations": []}).json() == {"saved": [], "dropped": 0}
    assert mac.get("/api/conversations/extraction/next").json()["conversationId"] is None

def test_updates_keep_the_previous_text_and_never_touch_user_memories(phone):
    conversation_id = learning_ready(phone, "I live in Bengaluru now", "I like jazz music", "I have a cat called Miso")
    job = claimed(phone, conversation_id)
    learned = phone.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": [
        {"op": "add", "text": "I live in Bengaluru.", "kind": "place", "category": "place", "evidence": "I live in Bengaluru now"}]}).json()["saved"][0]
    mine = remember(phone, "I like jazz music", by="user").json()["memory"]
    second = started(phone)["conversation"]["id"]
    talk = Speaker(phone, second)
    for text in ("I moved to Pune last month", "I don't like jazz music anymore", "Order groceries"): talk.say(("user", text))
    phone.post(f"/api/conversations/{second}/pause")
    job = claimed(phone, second)
    result = phone.post("/api/memory/learned", json={"conversationId": second, "claimId": job["claimId"], "operations": [
        {"op": "update", "id": learned["id"], "text": "I moved to Pune.", "kind": "place", "category": "place", "evidence": "I moved to Pune last month"},
        {"op": "update", "id": mine["id"], "text": "I don't like jazz music.", "category": "preference", "evidence": "I don't like jazz music anymore"}]}).json()
    assert [item["text"] for item in result["saved"]] == ["I moved to Pune."] and result["dropped"] == 1
    assert phone.post(f"/api/memory/{learned['id']}/undo").json()["memory"]["text"] == "I live in Bengaluru."

def test_forgetting_a_conversation_removes_what_was_learned_from_it(phone):
    conversation_id = learning_ready(phone, "I work at Acme Labs", "I like jazz", "I have a cat called Miso")
    job = claimed(phone, conversation_id)
    saved = phone.post("/api/memory/learned", json={"conversationId": conversation_id, "claimId": job["claimId"], "operations": [
        {"op": "add", "text": "I work at Acme Labs.", "category": "work", "evidence": "I work at Acme Labs"},
        {"op": "add", "text": "I have a cat called Miso.", "category": "fact", "evidence": "I have a cat called Miso"}]}).json()["saved"]
    phone.post(f"/api/memory/{saved[1]['id']}", json={"pinned": True})
    assert phone.post(f"/api/conversations/{conversation_id}/forget").json()["learnedRemoved"] == 1
    assert [item["text"] for item in memories(phone)] == ["I have a cat called Miso."]

def test_short_or_unlearned_conversations_are_skipped(phone):
    turn_on(phone, learn=False)
    conversation_id = started(phone)["conversation"]["id"]
    talk = Speaker(phone, conversation_id)
    for text in ("a", "b", "c", "d"): talk.say(("user", text))
    phone.post(f"/api/conversations/{conversation_id}/pause")
    assert phone.get("/api/conversations/extraction/next").json()["conversationId"] is None
    phone.post("/api/memory/settings", json={"learn": True})
    short = started(phone)["conversation"]["id"]
    Speaker(phone, short).say(("user", "hi"), ("user", "bye"))
    phone.post(f"/api/conversations/{short}/pause")
    assert phone.get("/api/conversations/extraction/next").json()["conversationId"] is None

def test_long_conversations_are_learned_from_every_20_user_turns(phone):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    talk = Speaker(phone, conversation_id)
    talk.say(*[("user", f"thing {index}") for index in range(20)])
    assert phone.get("/api/conversations/extraction/next").json()["conversationId"] == conversation_id

def test_a_device_that_continues_its_own_conversation_keeps_numbering(phone, mac):
    turn_on(phone)
    conversation_id = started(phone)["conversation"]["id"]
    Speaker(phone, conversation_id).say(("user", "one"), ("orbit", "two"))
    started(mac, conversation_id)
    again = started(phone, conversation_id)["conversation"]
    assert again["nextSeq"] == 2
    talk = Speaker(phone, conversation_id); talk.seq = again["nextSeq"]
    assert talk.say(("user", "three")).json()["added"] == 1
