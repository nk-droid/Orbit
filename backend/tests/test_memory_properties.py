"""Property tests for memory (spec tasks 4, 11 and 18): secrets, provenance, and upload ordering under retries and take-overs."""
import random
import sqlite3
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule
from orbit.main import app
from orbit.memory import guard
from orbit.tasks import store
from memory_helpers import KEY, Device, turn_on, started
from task_helpers import install_identity

def card(prefix: str, length: int, rng: random.Random) -> str:
    """A Luhn-valid card number with the given issuer prefix."""
    digits = [int(c) for c in prefix] + [rng.randrange(10) for _ in range(length - len(prefix) - 1)]
    for check in range(10):
        if guard.luhn("".join(map(str, digits + [check]))): return "".join(map(str, digits + [check]))
    raise AssertionError

@settings(max_examples=200, deadline=None)
@given(st.sampled_from(["4", "51", "37", "6011"]), st.sampled_from([15, 16]), st.integers(0, 10**9), st.sampled_from(["", " ", "-"]),
       st.sampled_from(["my card is {}", "{} is the card", "use {} for payments", "card: {}"]))
def test_generated_card_numbers_are_always_refused(prefix, length, seed, separator, template):
    number = card(prefix, length, random.Random(seed))
    spaced = separator.join(number[i:i + 4] for i in range(0, len(number), 4)) if separator else number
    assert guard.sensitive(template.format(spaced)) is not None

@settings(max_examples=200, deadline=None)
@given(st.integers(1000, 99_999_999), st.sampled_from(["OTP", "one-time code", "PIN", "verification code", "2FA", "CVV", "passcode"]), st.sampled_from(["my {w} is {n}", "{w}: {n}", "the {w} {n}"]))
def test_codes_and_pins_are_always_refused(number, word, template):
    assert guard.sensitive(template.format(w=word, n=number)) is not None

@settings(max_examples=150, deadline=None)
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", min_size=36, max_size=60))
def test_api_keys_and_tokens_are_always_refused(tail):
    for text in (f"AIza{tail}", f"sk-{tail}", f"ghp_{tail}", "-----BEGIN PRIVATE KEY-----"):
        assert guard.sensitive(f"my key {text}") is not None

WORDS = st.sampled_from(["jazz", "tea", "pune", "running", "acme", "miso", "cricket", "piano", "chess", "goa", "monday", "coffee"])

@settings(max_examples=300, deadline=None)
@given(st.lists(st.lists(WORDS, min_size=1, max_size=6).map(" ".join), min_size=1, max_size=5), st.lists(WORDS, min_size=1, max_size=6).map(" ".join))
def test_evidence_must_be_the_users_own_words(said, evidence):
    """quoted() is true only when the evidence really is inside one of the user's turns."""
    assert guard.quoted(evidence, said) == any(" ".join(evidence.lower().split()) in " ".join(turn.lower().split()) for turn in said)

@settings(max_examples=300, deadline=None)
@given(st.integers(0, 9999), st.sampled_from(["Priya", "Bengaluru", "Acme", "Miso"]), st.sampled_from(["I meet {} on Monday", "My friend {} likes tea", "I work at {}"]))
def test_learned_facts_cannot_invent_names_or_numbers(number, name, template):
    evidence = template.format(name)
    assert guard.anchored(template.format(name), evidence)
    assert not guard.anchored(template.format(name) + f" at {number}", evidence) or str(number) in evidence
    other = "Zanzibar" if name != "Zanzibar" else "Quito"
    assert not guard.anchored(template.format(other), evidence)

# ----- HTTP state machine: uploads, retries and take-overs -------------------------------------------------------
class Uploads(RuleBasedStateMachine):
    """Two devices upload turns, retry them, and take the conversation over from each other in random order."""
    @initialize()
    def setup(self):
        self.patch = pytest.MonkeyPatch()
        self.patch.setenv("ORBIT_DATA_KEY", KEY)
        self.patch.setenv("ORBIT_DB_PATH", f"/tmp/orbit-memory-props-{uuid4()}.sqlite3")
        install_identity()
        self.client = TestClient(app); self.client.__enter__()
        self.devices = [Device(self.client, platform="android", name="Phone"), Device(self.client, platform="macos", name="Mac")]
        turn_on(self.devices[0])
        self.conversation = started(self.devices[0])["conversation"]["id"]
        self.holder, self.seq, self.sent = 0, [0, 0], {}   # sent: (device index, seq) -> text accepted by the server
    def teardown(self):
        self.client.__exit__(None, None, None); app.dependency_overrides.clear(); self.patch.undo()

    @rule(who=st.integers(0, 1), count=st.integers(1, 3), retry=st.booleans())
    def upload(self, who, count, retry):
        device = self.devices[who]
        start = self.seq[who] - count if retry and self.seq[who] >= count else self.seq[who]
        batch = [{"seq": start + i, "role": "user", "text": f"d{who}-{start + i}"} for i in range(count)]
        reply = device.post(f"/api/conversations/{self.conversation}/turns", json={"turns": batch})
        if who == self.holder:
            assert reply.status_code == 200, reply.text
            for turn in batch: self.sent.setdefault((who, turn["seq"]), turn["text"])
            self.seq[who] = max(self.seq[who], start + count)
        else:
            assert reply.status_code == 409 and reply.json()["detail"]["code"] == "conversation_moved"

    @rule(who=st.integers(0, 1))
    def take_over(self, who):
        reply = self.devices[who].post("/api/conversations", json={"operationId": str(uuid4()), "continue": self.conversation})
        assert reply.status_code == 200, reply.text
        self.holder = who

    @invariant()
    def stored_once_and_in_order(self):
        if not hasattr(self, "conversation"): return
        raw = sqlite3.connect(store.reminders.database_path())
        rows = raw.execute("SELECT device_id, seq FROM conversation_turns ORDER BY at, device_id, seq").fetchall()
        ids = {device.id: index for index, device in enumerate(self.devices)}
        keys = [(ids[device_id], seq) for device_id, seq in rows]
        assert len(keys) == len(set(keys)) == len(self.sent)
        for who in (0, 1):
            mine = [seq for index, seq in keys if index == who]
            assert mine == sorted(mine)

Uploads.TestCase.settings = settings(max_examples=25, stateful_step_count=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
test_uploads_are_stored_once_in_order_and_follow_the_lease = Uploads.TestCase
