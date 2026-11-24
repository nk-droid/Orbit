"""Parallel tool calls (spec: .kiro/specs/parallel-tools): the per-provider limiter, bounded retries, Notion `pages`,
list IDs, and the approval-time guards. Timing bounds use a 300 ms fake provider: 10 reads with a cap of 3 take about
1.2 s, one at a time would take 3 s."""
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st
from mcp.types import CallToolResult, TextContent
from orbit import limiter
from orbit.notion import transport as notion_transport
from orbit.github import transport as github_transport
from orbit.workspace import transport as workspace_transport
from orbit.workspace.config import WorkspaceError
from orbit.notion.intents import page_id
from test_notion import notion, connect as notion_connect, intent as notion_intent, wait as notion_wait  # noqa: F401 (fixture)
from test_github import github, connect as github_connect, intent as github_intent, wait as github_wait, approve as github_approve  # noqa: F401 (fixture)
CONFIG = json.loads((Path(__file__).resolve().parents[2] / "shared/config/parallel.json").read_text())
DELAY = 0.3
def slow(monkeypatch, module, attr, counter, delay=DELAY, only=None, name_at=1):
    """Wraps a provider call so it takes `delay` seconds and counts how many run at once (`only` limits it to some tool names)."""
    original = getattr(module, attr)
    async def wrapped(*args, **kwargs):
        name = args[name_at] if len(args) > name_at else None
        if only and name not in only: return await original(*args, **kwargs)
        counter["now"] += 1; counter["peak"] = max(counter["peak"], counter["now"]); counter["calls"] += 1
        try:
            await asyncio.sleep(delay)
            return await original(*args, **kwargs)
        finally: counter["now"] -= 1
    monkeypatch.setattr(module, attr, wrapped)
def counter(): return {"now": 0, "peak": 0, "calls": 0}
# ----- the limiter itself -----
def test_config_classifies_every_parallel_provider():
    assert set(CONFIG["providers"]) == {"notion", "github", "google", "maps"}
    assert all(CONFIG["tools"][name] == "parallel" for name in ("notion", "github", "google_workspace", "google_maps"))
    assert CONFIG["providers"]["github"]["approvedRuns"] == 1 and CONFIG["clientCalls"] == 4 and CONFIG["group"]["max"] == 10
def test_slots_cap_in_flight_calls_per_connection_and_keep_connections_apart():
    seen = counter()
    async def work():
        async with limiter.slot("notion", "alice", "c1"):
            seen["now"] += 1; seen["peak"] = max(seen["peak"], seen["now"])
            await asyncio.sleep(0.05); seen["now"] -= 1
    async def other():
        async with limiter.slot("notion", "alice", "c2"): await asyncio.sleep(0.05)
    async def main():
        started = time.monotonic()
        await asyncio.gather(*(work() for _ in range(9)), *(other() for _ in range(3)))
        return time.monotonic() - started
    elapsed = asyncio.run(main())
    assert seen["peak"] == CONFIG["providers"]["notion"]["inFlight"] == 3
    assert elapsed < 0.3, "the other connection's calls don't wait for c1's slots"
class Limited(WorkspaceError): pass
def test_a_read_with_a_short_wait_hint_is_retried_once_and_without_a_hint_not_at_all():
    calls, waits = [], []
    async def sleep(seconds): waits.append(seconds)
    def flaky(fail_times, wait):
        async def work():
            calls.append(1)
            if len(calls) <= fail_times: raise limiter.rate_limited(Limited, "slow down", wait)
            return "ok"
        return work
    assert asyncio.run(limiter.read_with_retry("notion", flaky(1, 1.0), sleep)) == "ok" and len(calls) == 2 and waits == [1.0]
    calls.clear(); waits.clear()
    with pytest.raises(Limited): asyncio.run(limiter.read_with_retry("notion", flaky(5, 1.0), sleep))
    assert len(calls) == 2, "retried once, never twice"
    calls.clear(); waits.clear()
    with pytest.raises(Limited): asyncio.run(limiter.read_with_retry("notion", flaky(1, None), sleep))
    assert len(calls) == 1 and waits == [], "no hint, no retry"
    calls.clear()
    with pytest.raises(Limited): asyncio.run(limiter.read_with_retry("notion", flaky(1, 60.0), sleep))
    assert len(calls) == 1, "a wait longer than maxWaitSeconds isn't retried"
def test_wait_hints_come_from_headers_or_the_provider_field():
    assert limiter.wait_hint({"Retry-After": "3"}) == 3.0
    assert 0 <= limiter.wait_hint({"x-ratelimit-reset": str(int(time.time()) + 4)}) <= 4.5
    assert limiter.wait_hint(value=2) == 2.0 and limiter.wait_hint({}) is None
@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(provider=st.sampled_from(sorted(CONFIG["providers"])), plan=st.lists(st.tuples(st.floats(0, 0.004), st.sampled_from(["ok", "fail", "limited_once", "limited_always"])), min_size=1, max_size=10))
def test_property_every_call_returns_once_within_the_cap(provider, plan):
    """For random batches: each call returns exactly once, in-flight never exceeds the cap, retries happen at most once, failures keep their codes."""
    cap, state, attempts = CONFIG["providers"][provider]["inFlight"], counter(), [0] * len(plan)
    async def one(index, delay, outcome):
        async def work():
            async with limiter.slot(provider, "prop", "c"):
                state["now"] += 1; state["peak"] = max(state["peak"], state["now"]); attempts[index] += 1
                try:
                    await asyncio.sleep(delay)
                    if outcome == "fail": raise Limited("tool_error", "no", 502)
                    if outcome == "limited_always" or (outcome == "limited_once" and attempts[index] == 1): raise limiter.rate_limited(Limited, "slow", 0)
                    return index
                finally: state["now"] -= 1
        try: return await limiter.read_with_retry(provider, work)
        except Limited as error: return error.detail["code"]
    async def main(): return await asyncio.gather(*(one(index, delay, outcome) for index, (delay, outcome) in enumerate(plan)))
    results = asyncio.run(main())
    assert len(results) == len(plan) and state["peak"] <= cap
    for index, ((_, outcome), result) in enumerate(zip(plan, results)):
        assert attempts[index] <= 2
        if outcome in ("ok", "limited_once"): assert result == index
        elif outcome == "fail": assert result == "tool_error" and attempts[index] == 1
        else: assert result == "rate_limited" and attempts[index] == 2
# ----- Notion -----
def test_notion_list_items_get_ids_from_their_urls():
    assert page_id("https://www.notion.so/Launch-plan-1a2b3c4d5e6f708192a3b4c5d6e7f809") == "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809"
    assert page_id("https://www.notion.so/acme/1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809?pvs=4") == "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809"
    assert page_id("https://www.notion.so/no-id-here") is None and page_id(None) is None
def test_notion_recent_list_gives_the_model_ids_it_can_open(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    fake.results["notion-list-recent-pages"] = {"pages": [{"type": "page", "title": "Launch", "url": "https://www.notion.so/Launch-1a2b3c4d5e6f708192a3b4c5d6e7f809"}]}
    item = notion_intent(client, "recent", row["id"]).json()["card"]["items"][0]
    assert item["id"] == "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809"
def test_notion_pages_reads_ten_pages_in_parallel_within_the_cap(notion, monkeypatch):
    client, fake, owner = notion
    row = notion_connect(client, fake)
    for index in range(10): fake.page(f"p{index}", f"Page {index}", edited=f"2026-11-2{index % 10}T10:00:00Z")["text"] = "x" * 5000
    seen = counter()
    slow(monkeypatch, notion_transport, "call_with_token", seen, only={"notion-fetch"})
    started = time.monotonic()
    value = notion_intent(client, "pages", row["id"], pageIds=[f"p{index}" for index in range(10)]).json()
    elapsed = time.monotonic() - started
    assert elapsed < 1.5, f"10 reads at 300 ms each took {elapsed:.2f} s"
    assert seen["peak"] == 3 and seen["calls"] == 10
    items = value["card"]["items"]
    assert value["cardKind"] == "notion_pages" and [item["id"] for item in items] == [f"p{index}" for index in range(10)]
    assert all(item["status"] == "succeeded" and len(item["markdown"]) <= CONFIG["batchChars"]["notion"] + 1 and item["truncated"] for item in items)
    assert len(value["actions"]) == 10, "each page is its own read action (audit, purge, guard)"
def test_notion_pages_partial_failure_rate_limit_retry_and_limits(notion):
    client, fake, owner = notion
    row = notion_connect(client, fake)
    fake.page("a", "A"); fake.page("b", "B")
    limited = {"count": 0}
    def fetch(arguments):
        if arguments["id"] == "b" and limited["count"] == 0:
            limited["count"] += 1
            return CallToolResult(content=[TextContent(type="text", text="rate limited")], structuredContent={"error": {"code": "rate_limited", "retry_after_seconds": 0.05}}, isError=True)
        page = fake.pages.get(arguments["id"])
        if not page: return CallToolResult(content=[TextContent(type="text", text="page_not_found")], structuredContent={"error": {"code": "page_not_found"}}, isError=True)
        return {key: value for key, value in page.items() if key != "comments"}
    fake.results["notion-fetch"] = fetch
    value = notion_intent(client, "pages", row["id"], pageIds=["a", "b", "missing"]).json()
    items = {item["id"]: item for item in value["card"]["items"]}
    assert items["a"]["status"] == "succeeded" and items["b"]["status"] == "succeeded", "the rate-limited read was retried once"
    assert items["missing"]["status"] == "failed" and items["missing"]["code"] == "no_access"
    assert sum(1 for name, arguments in fake.calls if name == "notion-fetch" and arguments["id"] == "b") == 2
    before = len(fake.calls)
    eleven = notion_intent(client, "pages", row["id"], pageIds=[f"x{index}" for index in range(11)])
    assert eleven.status_code == 422 and eleven.json()["detail"]["code"] == "invalid_params" and len(fake.calls) == before
def test_notion_private_read_in_a_batch_still_triggers_the_guard(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    fake.page("diary", "Diary", path=("Private",)); fake.page("team", "Team notes", path=("Engineering",))
    notion_intent(client, "pages", row["id"], pageIds=["team", "diary"])
    after = notion_intent(client, "comment", row["id"], pageId="team", text="hi").json()["action"]
    assert after["tier"] == "high"
def test_notion_approval_rechecks_the_guard_for_a_write_prepared_before_a_private_read(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    fake.page("diary", "Diary", path=("Private",)); fake.page("team", "Team notes", path=("Engineering",))
    review = notion_intent(client, "comment", row["id"], pageId="team", text="hi").json()["action"]
    assert review["tier"] == "write"
    notion_intent(client, "page", row["id"], pageId="diary")  # ran in parallel in the same turn, recorded after the review
    response = client.post(f"/api/notion/actions/{review['id']}/approve", json={"digest": review["digest"]})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "review_changed"
    assert not any(name == "notion-create-comment" for name, _ in fake.calls)
def test_notion_approved_change_is_not_retried_on_rate_limit(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    fake.page("team", "Team notes", path=("Engineering",))
    fake.results["notion-create-comment"] = lambda arguments: CallToolResult(content=[TextContent(type="text", text="rate limited")], structuredContent={"error": {"code": "rate_limited", "retry_after_seconds": 0}}, isError=True)
    review = notion_intent(client, "comment", row["id"], pageId="team", text="hi").json()["action"]
    client.post(f"/api/notion/actions/{review['id']}/approve", json={"digest": review["digest"]})
    done = notion_wait(client, review["id"])
    assert done["status"] == "failed" and sum(1 for name, _ in fake.calls if name == "notion-create-comment") == 1
def test_three_notion_reviews_approved_together_each_run_once(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    for name in ("a", "b", "c"): fake.page(name, name.upper(), path=("Engineering",))
    reviews = [notion_intent(client, "comment", row["id"], pageId=name, text="shipped").json()["action"] for name in ("a", "b", "c")]
    with ThreadPoolExecutor(6) as pool:  # two devices approving the same group at once
        responses = list(pool.map(lambda review: client.post(f"/api/notion/actions/{review['id']}/approve", json={"digest": review["digest"], "via": "voice"}), reviews * 2))
    assert all(response.status_code == 200 for response in responses)
    assert [notion_wait(client, review["id"])["status"] for review in reviews] == ["succeeded"] * 3
    assert sum(1 for name, _ in fake.calls if name == "notion-create-comment") == 3
# ----- GitHub -----
def test_github_parallel_reads_share_the_cap_and_approved_runs_never_overlap(github, monkeypatch):
    client, fake, owner = github
    row = github_connect(client, fake)
    fake.repo("ada/site")
    for number in range(1, 11): fake.issue("ada/site", number, f"Issue {number}")
    seen = counter()
    slow(monkeypatch, github_transport, "call_with_token", seen, only={"issue_read", "add_issue_comment"}, name_at=2)
    started = time.monotonic()
    with ThreadPoolExecutor(10) as pool:
        values = list(pool.map(lambda number: github_intent(client, "issue", row["id"], repo="ada/site", number=number).json(), range(1, 11)))
    elapsed = time.monotonic() - started
    assert all(value["action"]["status"] == "succeeded" for value in values)
    # The issue intent may make more than one GitHub call per issue; the bound scales with the calls made: well under serial.
    bound = -(-seen["calls"] // CONFIG["providers"]["github"]["inFlight"]) * DELAY + 0.6
    assert seen["peak"] == CONFIG["providers"]["github"]["inFlight"] and elapsed < min(bound, seen["calls"] * DELAY / 2), f"{elapsed:.2f} s for {seen['calls']} calls, peak {seen['peak']}"
    limiter.reset_stats()
    reviews = [github_intent(client, "comment", row["id"], repo="ada/site", number=number, body="ok").json()["action"] for number in (1, 2)]
    with ThreadPoolExecutor(2) as pool: list(pool.map(lambda review: github_approve(client, review), reviews))
    assert [github_wait(client, review["id"])["status"] for review in reviews] == ["succeeded"] * 2
    assert limiter.in_flight("github", owner["uid"], row["id"], "approved")["peak"] == 1
def test_github_approval_rechecks_the_private_to_public_guard(github):
    client, fake, _ = github
    row = github_connect(client, fake)
    fake.repo("ada/secret", "private"); fake.issue("ada/secret", 1, "Keys"); fake.repo("ada/site"); fake.issue("ada/site", 2, "Public issue")
    review = github_intent(client, "comment", row["id"], repo="ada/site", number=2, body="hello").json()["action"]
    assert review["tier"] == "write"
    github_intent(client, "issue", row["id"], repo="ada/secret", number=1)
    response = github_approve(client, review)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "review_changed"
# ----- Google Workspace and Maps -----
class SlowMCP:
    def __init__(self, seen): self.seen = seen
    async def call_tool(self, name, arguments):
        self.seen["now"] += 1; self.seen["peak"] = max(self.seen["peak"], self.seen["now"]); self.seen["calls"] += 1
        try: await asyncio.sleep(DELAY); return {"ok": name}
        finally: self.seen["now"] -= 1
@pytest.mark.parametrize("mode", ["mcp", "rest"])
def test_google_reads_are_capped_per_account_and_approved_runs_skip_the_call_slot(monkeypatch, mode):
    seen = counter()
    monkeypatch.setenv("ORBIT_GOOGLE_TRANSPORT", mode)
    if mode == "mcp":
        @asynccontextmanager
        async def session(uid, connection_id, service, elicitation): yield SlowMCP(seen)
        monkeypatch.setattr(workspace_transport, "_session", session)
    else:
        slow = SlowMCP(seen)
        async def rest_call(uid, connection_id, service, name, arguments): return await slow.call_tool(name, arguments)
        monkeypatch.setattr(workspace_transport.rest, "call", rest_call)
    async def main():
        started = time.monotonic()
        await asyncio.gather(*(workspace_transport.call("alice", "g1", "gmail", "get_message", {}, None) for _ in range(10)))
        reads = time.monotonic() - started
        seen["peak"] = 0
        async def approved():
            async with limiter.approved("google", "alice", "g1"): return await workspace_transport.call("alice", "g1", "gmail", "send", {}, None)
        async def hold_reads():  # every read slot busy: an approved change waiting on the user mustn't need one
            async with limiter.slot("google", "alice", "g1"): await asyncio.sleep(DELAY * 2)
        started = time.monotonic()
        await asyncio.gather(*(hold_reads() for _ in range(CONFIG["providers"]["google"]["inFlight"])), approved())
        return reads, time.monotonic() - started
    reads, mixed = asyncio.run(main())
    assert reads < 1.5 and mixed < DELAY * 2 + 0.25
def test_maps_requests_are_capped_per_account(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from orbit.accounts import Account, current_account
    from orbit.main import app
    from orbit.maps import client as maps_client
    from fake_mcp import sample
    monkeypatch.setenv("ORBIT_MAPS_API_KEY", "test-key")
    seen = counter()
    async def call(name, arguments):
        seen["now"] += 1; seen["peak"] = max(seen["peak"], seen["now"])
        try:
            await asyncio.sleep(DELAY)
            value = sample("search_places")
            return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))], structuredContent=value, isError=False)
        finally: seen["now"] -= 1
    monkeypatch.setattr(maps_client, "call", call)
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="a@example.invalid", emailVerified=True)
    try:
        with TestClient(app) as client, ThreadPoolExecutor(8) as pool:
            started = time.monotonic()
            codes = list(pool.map(lambda _: client.post("/api/maps/tool", json={"operation": "places", "operationId": str(uuid4()), "params": {"query": "cafes"}}).status_code, range(8)))
            elapsed = time.monotonic() - started
    finally: app.dependency_overrides.clear()
    assert codes == [200] * 8 and seen["peak"] <= CONFIG["providers"]["maps"]["inFlight"] and elapsed < 1.5
def test_notion_all_pages_browses_every_section_without_a_query(notion):
    client, fake, _ = notion
    row = notion_connect(client, fake)
    fake.page("11111111-2222-4333-8444-555555555555", "Created doc", path=("Engineering",))
    url = lambda key: f"https://www.notion.so/{key}"
    private = {None: {"results": [{"type": "page", "title": "Diary", "url": url("Diary-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")}], "nextCursor": "c2"},
               "c2": {"results": [{"type": "page", "title": "Ideas", "url": url("Ideas-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")}]}}
    fake.results["notion-list-private-pages"] = lambda arguments: private[arguments.get("cursor")]
    fake.results["notion-list-shared-pages"] = {"results": [{"type": "page", "title": "Ideas", "url": url("Ideas-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")}, {"type": "page", "title": "Team wiki", "url": url("Wiki-cccccccccccccccccccccccccccccccc")}]}
    fake.results["notion-list-favorite-pages"] = {"results": []}
    fake.results["notion-get-teams"] = {"joinedTeams": [{"id": "team-1", "name": "Engineering"}], "otherTeams": [], "hasMore": False}
    value = notion_intent(client, "all_pages", row["id"]).json()
    items = value["card"]["items"]
    assert [item["title"] for item in items[:3]] == ["Diary", "Ideas", "Team wiki"], "private (both cursor pages), then shared, duplicates dropped"
    assert {item["section"] for item in items} >= {"Private", "Shared with you"} and all(item["id"] for item in items), "every item has an ID the model can open"
    assert value["card"]["intent"] == "all_pages" and value["message"].startswith(f"Found {len(items)} pages")
    searches = [arguments for name, arguments in fake.calls if name == "notion-search"]
    assert {"query": "", "filters": {"teamspace_ids": ["team-1"]}, "page_size": 50} in searches and {"query": "", "filters": {"created_by_user_ids": ["me"]}, "page_size": 50} in searches
    assert any(item["title"] == "Created doc" for item in items)
    assert len(fake.calls) == len([1 for name, _ in fake.calls if name.startswith("notion-")])
