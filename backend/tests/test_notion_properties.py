"""Property tests for Notion (spec Requirement 8.3): tier policy, URL validator, refresh rotation and the action state machine."""
import asyncio
import time
import pytest
from cryptography.fernet import Fernet
from hypothesis import HealthCheck, given, settings, strategies as st
from mcp.types import Tool, ToolAnnotations
from orbit.notion import gateway, oauth, policy
from orbit.notion.config import POLICY, seal, unseal
from orbit.notion.store import database
from notion_fake import FakeNotion
ORDER = policy.ORDER
names = st.one_of(st.sampled_from(POLICY["read"] + POLICY["high"] + POLICY["blocked"] + ["notion-create-pages", "notion-update-page", "notion-move-pages", "notion-create-comment"]),
                  st.from_regex(r"notion-[a-z-]{1,20}", fullmatch=True), st.text(max_size=30))
hints = st.one_of(st.none(), st.booleans())
@settings(max_examples=400, deadline=None)
@given(name=names, read_hint=hints, destructive=hints)
def test_base_tier_never_below_configuration(name, read_hint, destructive):
    tier = policy.base_tier(Tool(name=name, inputSchema={"type": "object"}, annotations=ToolAnnotations(readOnlyHint=read_hint, destructiveHint=destructive)))
    if name in POLICY["blocked"]: assert tier == "blocked"; return
    if name not in POLICY["read"]: assert tier != "read", "unknown or write tools are never read"
    if name in POLICY["high"] or destructive is True: assert ORDER[tier] >= ORDER["high"]
    if read_hint is False: assert tier != "read"
args = st.recursive(st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=12)), lambda children: st.one_of(st.lists(children, max_size=14), st.dictionaries(st.sampled_from(["pages", "page_ids", "page_id", "parent", "events", "attendees", "x", "properties"]), children, max_size=5)), max_leaves=30)
@pytest.fixture
def storage(monkeypatch):
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(name=names, arguments=st.dictionaries(st.sampled_from(["pages", "page_ids", "page_id", "parent", "events", "properties", "x"]), args, max_size=5), private=st.booleans())
def test_run_time_tier_only_goes_up(storage, name, arguments, private):
    tool = Tool(name=name, inputSchema={"type": "object"}, annotations=ToolAnnotations())
    with database() as db: db.execute("DELETE FROM notion_private_reads")
    if private: policy.note_private_read("u")
    tier, warnings = policy.resolve("u", tool, arguments, {})
    assert ORDER[tier] >= ORDER[policy.base_tier(tool)]
    if tier not in ("read", "blocked") and policy.count(arguments) > POLICY["bulkLimit"]: assert tier == "high"
    if private and name in POLICY["guard"]["sharedLocationTools"] and tier != "blocked": assert tier == "high", "unknown target locations count as shared inside the guard window"
good_paths = st.text(alphabet=st.characters(min_codepoint=48, max_codepoint=122, blacklist_characters="\\"), max_size=30)
@settings(max_examples=400, deadline=None)
@given(scheme=st.sampled_from(["https", "http", "javascript", "HTTPS", "ftp"]), host=st.sampled_from(["www.notion.so", "notion.so", "app.notion.com", "app.notion.com.evil.test", "notion.com", "notion.so.evil.test", "evil.test", "www.notion.so@evil.test", "xn--notion-so.test", "www.notion.site", "WWW.NOTION.SO"]),
       port=st.sampled_from(["", ":443", ":8443"]), user=st.sampled_from(["", "a:b@"]), path=good_paths)
def test_url_validator_allows_only_notion_https(scheme, host, port, user, path):
    url = f"{scheme}://{user}{host}{port}/{path}"
    result = gateway.safe_url(url)
    allowed = scheme.lower() == "https" and host.lower() in ("www.notion.so", "notion.so", "app.notion.com") and port in ("", ":443") and not user
    if result is not None: assert allowed, url
    from urllib.parse import urlsplit
    if result is not None: assert urlsplit(result).hostname in POLICY["allowedHosts"]
# ----- refresh rotation (a random schedule against the fake that revokes the grant on replay) -----
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(schedule=st.lists(st.tuples(st.sampled_from(["expire", "fresh"]), st.integers(min_value=1, max_value=5), st.sampled_from([None, "transient", "invalid_grant"])), min_size=1, max_size=8))
def test_refresh_never_overlaps_never_replays_and_stops_on_invalid_grant(monkeypatch, schedule):
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    fake = FakeNotion().install(monkeypatch)
    async def scenario():
        with database() as db: db.execute("DELETE FROM notion_connections"); db.execute("DELETE FROM notion_clients")  # sealed with an earlier example's key
        meta = await oauth.discover(); reg = await oauth.client_for(meta)
        grant = "g"; fake.grants[grant] = {"current": None, "previous": None, "revoked": False}
        issued = fake._issue(grant)
        now = time.time()
        with database() as db:
            db.execute("INSERT INTO notion_connections VALUES ('u','c',?,?,'user','ws','Acme','Ada','person','Acme',?,?,0,1,'connected',?,?)",
                       (meta["issuer"], reg["client_id"], seal({"access_token": issued["access_token"], "refresh_token": issued["refresh_token"], "expires_at": now + 3600}), now + 3600, now, now))
        dead = False
        for when, parallel, failure in schedule:
            if when == "expire" and not dead:
                with database() as db: row = db.execute("SELECT tokens FROM notion_connections WHERE id='c'").fetchone()
                tokens = unseal(row["tokens"]); tokens["expires_at"] = time.time() - 1
                with database() as db: db.execute("UPDATE notion_connections SET tokens=? WHERE id='c'", (seal(tokens),))
            if failure: fake.fail_refresh = [failure] * (3 if failure == "transient" else 1)
            before = fake.refresh_calls
            results = await asyncio.gather(*[oauth.access_token("u", "c") for _ in range(parallel)], return_exceptions=True)
            fake.fail_refresh = []
            codes = {getattr(item, "detail", {}).get("code") for item in results if isinstance(item, Exception)}
            if dead: assert codes == {"reconnect_required"} and fake.refresh_calls == before, "a dead connection is never refreshed again"
            if failure == "invalid_grant" and when == "expire" and not dead:
                assert "reconnect_required" in codes and fake.refresh_calls - before == 1, "invalid_grant is never retried"
            if "reconnect_required" in codes and not dead:
                # The connection ended (a token still expired after an earlier transient failure can hit invalid_grant on any step).
                assert fake.refresh_calls - before == 1, "invalid_grant is never retried"
                dead = True
        assert fake.max_in_flight <= 1, "two refreshes ran at once"
        assert fake.replays == 0, "a rotated-away refresh token was sent"
    asyncio.run(scenario())
# ----- action state machine: random approvals, page edits, cancels, restarts and checks against one pending comment -----
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=st.lists(st.sampled_from(["approve", "approve_wrong", "approve_twice", "edit", "cancel", "restart", "check", "wait"]), min_size=1, max_size=10))
def test_an_action_writes_at_most_once_and_never_on_a_stale_page(monkeypatch, steps):
    from uuid import uuid4
    from orbit.notion.config import NotionError
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    fake = FakeNotion().install(monkeypatch)
    async def scenario():
        with database() as db:
            for table in ("notion_connections", "notion_clients", "notion_actions", "notion_private_reads"): db.execute(f"DELETE FROM {table}")
        meta = await oauth.discover(); reg = await oauth.client_for(meta)
        fake.grants["g"] = {"current": None, "previous": None, "revoked": False}; issued = fake._issue("g"); now = time.time()
        with database() as db:
            db.execute("INSERT INTO notion_connections VALUES ('u','c',?,?,'user','ws','Acme','Ada','person','Acme',?,?,0,1,'connected',?,?)",
                       (meta["issuer"], reg["client_id"], seal({"access_token": issued["access_token"], "refresh_token": issued["refresh_token"], "expires_at": now + 3600}), now + 3600, now, now))
        fake.page("p", "Plan")
        prepared = (await gateway.invoke("u", "c", "notion-create-comment", {"page_id": "p", "markdown": "hi"}, uuid4(), intent="comment"))["action"]
        edited_before_run = False
        for step in steps:
            writes = [name for name, _ in fake.calls].count("notion-create-comment")
            try:
                if step == "approve": await gateway.approve("u", prepared["id"], prepared["digest"])
                elif step == "approve_wrong": await gateway.approve("u", prepared["id"], "0" * 64)
                elif step == "approve_twice": await asyncio.gather(gateway.approve("u", prepared["id"], prepared["digest"]), gateway.approve("u", prepared["id"], prepared["digest"]), return_exceptions=True)
                elif step == "edit":
                    fake.pages["p"]["page_last_edited_at"] = f"2026-11-22T{len(fake.calls) % 24:02d}:00:00Z-{uuid4().hex[:4]}"
                    if writes == 0: edited_before_run = True
                elif step == "cancel": gateway.cancel("u", prepared["id"])
                elif step == "restart":
                    with database() as db: db.execute("UPDATE notion_actions SET process_id='old' WHERE id=? AND status='executing'", (prepared["id"],))
                elif step == "check": await gateway.check("u", prepared["id"])
                else: await asyncio.sleep(0.02)
            except NotionError: pass
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        await gateway.shutdown()
        writes = [name for name, _ in fake.calls].count("notion-create-comment")
        assert writes <= 1, "an action wrote twice"
        if edited_before_run and writes == 1:
            # The edit must have come after approval started the run, never before it.
            first_edit = steps.index("edit"); approvals = [i for i, step in enumerate(steps) if step in ("approve", "approve_twice")]
            assert approvals and approvals[0] < first_edit, "a write ran on a page that changed after review"
    asyncio.run(scenario())
