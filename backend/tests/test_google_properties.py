"""Property tests for Gmail send, recipient extraction and the send state machine (spec task 12)."""
import pytest
import asyncio
import base64
import json
import os
import re
import tempfile
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4
import httpx
from cryptography.fernet import Fernet
from hypothesis import HealthCheck, assume, given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from orbit.workspace import auth, gateway, gmail_send, intents
from orbit.workspace.config import WorkspaceError, seal
from orbit.workspace.store import action, database

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=120)
LOCAL = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._+-", min_size=1, max_size=20).filter(lambda s: not s.startswith(".") and ".." not in s and not s.endswith("."))
ADDRESS = st.builds(lambda local, host: f"{local}@{host}.example", LOCAL, st.text(alphabet="abcdefghij0123456789", min_size=1, max_size=10))
ADVERSARIAL = st.sampled_from(["", "a@b", "a@b.c", "x\r\nBcc: y@z.test", "x@y.test\nCc: a@b.test", "<a@b.test>", "A <a@b.test>", "a@b.test, c@d.test", "a b@c.test", "a@b.test\x00", "a@b.test\u2028", "a@@b.test", "@b.test", "a@-b.test", "a@b..test"])

@settings(max_examples=400, deadline=None)
@given(st.lists(st.one_of(ADDRESS, ADVERSARIAL), max_size=6), st.lists(st.one_of(ADDRESS, ADVERSARIAL), max_size=4), TEXT, TEXT)
def test_the_builder_never_injects_headers_and_round_trips_what_it_accepts(to, cc, subject, body):
    try: to, cc, subject, body = gmail_send.check(to, cc, subject, body, None)
    except WorkspaceError: return
    message = gmail_send.build("me@sender.example", to, cc, subject, body, "<orbit.x@sender.example>")
    parsed = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(gmail_send.raw(message)))
    assert {name.lower() for name in parsed.keys()} <= {"from", "to", "cc", "subject", "message-id", "mime-version", "content-type", "content-transfer-encoding"}
    assert [a.addr_spec for a in parsed["To"].addresses] == to and [a.addr_spec for a in (parsed["Cc"].addresses if parsed["Cc"] else [])] == cc
    assert parsed["Subject"] == subject and parsed["Bcc"] is None and parsed["From"] == "me@sender.example"
    norm = lambda text: text.replace("\r\n", "\n").replace("\r", "\n")
    assert norm(parsed.get_content()).rstrip("\n") == norm(body).rstrip("\n") or norm(parsed.get_content()).strip() == norm(body).strip()
    assert len(to) + len(cc) <= 20 and all(gmail_send.ADDRESS.fullmatch(a) for a in to + cc)
    assert not re.search(r"[\r\n\x00]", subject)

@settings(max_examples=200, deadline=None)
@given(st.lists(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=40), max_size=8), st.lists(ADDRESS, min_size=1, max_size=5), st.text(alphabet="abcdefgh ", min_size=2, max_size=8))
def test_recipient_extraction_never_invents_an_address(junk, pool, query):
    threads = []
    for i, noise in enumerate(junk):
        pick = pool[i % len(pool)]
        threads.append({"id": f"t{i}", "messages": [{"id": f"m{i}", "sender": f"{query} {noise} <{pick}>", "toRecipients": [noise, pick], "ccRecipients": [noise + " " + query], "date": "2026-01-01"}]})
    card = intents.recipients({"threads": threads}, query, "own@example.invalid")
    present = json.dumps(threads).lower()
    assert len(card["candidates"]) <= 5
    for candidate in card["candidates"]:
        assert candidate["email"] in present and "@" in candidate["email"] and candidate["email"] != "own@example.invalid" and candidate["threadCount"] >= 1

class SendMachine(RuleBasedStateMachine):
    """One email through prepare, approve, undo, time, restarts, uncertain sends and reconciliation."""
    def __init__(self):
        super().__init__()
        self.dir = tempfile.TemporaryDirectory()
        self.env = {key: os.environ.get(key) for key in ("ORBIT_DB_PATH", "ORBIT_GOOGLE_TOKEN_KEY", "ORBIT_GOOGLE_OAUTH_CLIENT_FILE", "ORBIT_GMAIL_UNDO_SECONDS")}
        client = Path(self.dir.name) / "client.json"; client.write_text(json.dumps({"web": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}}))
        os.environ.update(ORBIT_DB_PATH=str(Path(self.dir.name) / "o.sqlite3"), ORBIT_GOOGLE_TOKEN_KEY=Fernet.generate_key().decode(), ORBIT_GOOGLE_OAUTH_CLIENT_FILE=str(client), ORBIT_GMAIL_UNDO_SECONDS="0.05")
        self.cid = str(uuid4())
        with database() as db: db.execute("INSERT INTO google_connections VALUES (?,?,?,?,?,?,?,?,?,'connected',?,?)", ("alice", self.cid, "g", "me@example.test", "w", "[]", '["gmail"]', seal({"access_token": "t", "refresh_token": "r", "expires_at": time.time() + 3600}), 1, time.time(), time.time()))
        self.loop = asyncio.new_event_loop(); self.mode = "ok"; self.found = None; self.rest = []; self.process = gateway.PROCESS_ID
        self.id = None; self.sends = 0; self.seen = []; self.terminal = None
        def handler(request):
            path = request.url.path; self.rest.append((request.method, path))
            if request.method == "POST" and path.endswith("/drafts"): return httpx.Response(200, json={"id": "d1"})
            if request.method == "POST" and path.endswith("/drafts/send"):
                self.sends += 1
                if self.mode == "timeout": raise httpx.ReadTimeout("slow", request=request)
                if self.mode == "refuse": return httpx.Response(403, json={})
                return httpx.Response(200, json={"id": "m1", "threadId": "t1"})
            if request.method == "GET" and path.endswith("/messages"): return httpx.Response(200, json={"messages": [{"id": "m1", "threadId": "t1"}] if self.found == "sent" else []})
            if request.method == "GET" and path.endswith("/drafts"): return httpx.Response(200, json={"drafts": [{"id": "d1"}] if self.found == "draft" else []})
            return httpx.Response(404, json={})
        gmail_send.HTTP["factory"] = lambda token: httpx.AsyncClient(base_url=gmail_send.API, transport=httpx.MockTransport(handler))
        async def nobody(*args, **kwargs): return []
        self.first_time = gmail_send.first_time; gmail_send.first_time = nobody
    def teardown(self):
        for task in asyncio.all_tasks(self.loop): task.cancel()
        try: self.loop.run_until_complete(asyncio.sleep(0.01))
        except Exception: pass
        self.loop.close()
        gmail_send.HTTP["factory"] = None; gmail_send.first_time = self.first_time; gateway.PROCESS_ID = self.process
        for key, value in self.env.items(): os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)
        self.dir.cleanup()
    def run(self, coro): return self.loop.run_until_complete(coro)
    def row(self): return action("alice", self.id)
    def status(self): return gateway.reconcile(self.row())["status"]
    @rule()
    def prepare(self):
        if self.id: return
        with database() as db: row = db.execute("SELECT * FROM google_connections WHERE id=?", (self.cid,)).fetchone()
        result = self.run(gmail_send.prepare("alice", row, {"to": ["a@example.test"], "subject": "s", "body": "b"}, uuid4()))
        self.id = result["action"]["id"]
    @rule()
    def approve(self):
        if self.id: self.run(gateway.approve("alice", self.id, self.row()["digest"]))
    @rule()
    def wrong_digest_approve(self):
        if not self.id: return
        try: self.run(gateway.approve("alice", self.id, "0" * 64))
        except WorkspaceError: pass
    @rule()
    def undo(self):
        if not self.id: return
        try: gateway.cancel("alice", self.id)
        except WorkspaceError: pass
    @rule(wait=st.sampled_from([0.01, 0.12]))
    def time_passes(self, wait): self.run(asyncio.sleep(wait))
    @rule(mode=st.sampled_from(["ok", "timeout", "refuse"]))
    def network(self, mode): self.mode = mode
    @rule(found=st.sampled_from([None, "sent", "draft"]))
    def check(self, found):
        self.found = found
        if self.id:
            try: self.run(gmail_send.check_gmail("alice", self.id))
            except WorkspaceError: pass
    @rule()
    def restart(self): gateway.PROCESS_ID = str(uuid4())
    @invariant()
    def at_most_one_send_and_the_rules_hold(self):
        if not self.id: return
        status = self.status(); self.seen.append(status)
        assert self.sends <= 1, "at most one drafts.send, ever"
        if "cancelled" in self.seen: assert self.sends == 0 and status == "cancelled", "nothing is sent after undo, and cancelled stays cancelled"
        if "succeeded" in self.seen: assert status == "succeeded", "succeeded is never downgraded"
        if "failed" in self.seen: assert status == "failed"
        if status == "unknown": assert self.sends <= 1, "an uncertain send is never repeated"
        if status == "succeeded" and self.sends == 0: assert self.found == "sent" or self.row()["result"] is not None
        creates = [r for r in self.rest if r == ("POST", f"{gmail_send.API.split('.com')[1]}/drafts")]
        assert len(creates) <= 1
SendMachine.TestCase.settings = settings(max_examples=int(os.getenv("ORBIT_PROPERTY_EXAMPLES", 50)), stateful_step_count=14, deadline=None, suppress_health_check=list(HealthCheck))
TestSendMachine = SendMachine.TestCase

def test_every_character_python_treats_as_a_line_break_is_refused_in_a_subject():
    # Found by Hypothesis: NEL (\x85) passed the old check, then the email library refused the header with a ValueError.
    breaks = [c for c in map(chr, range(0x3000)) if len(f"a{c}b".splitlines()) > 1]
    for c in breaks:
        with pytest.raises(WorkspaceError):
            gmail_send.check(["a@example.com"], [], f"Hi{c}Bcc: x@evil.example", "body", None)
