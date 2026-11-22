"""Property tests for GitHub (spec task 9): tier policy, the URL validator and the action state machine."""
import asyncio
import time
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from hypothesis import HealthCheck, given, settings, strategies as st
from mcp.types import Tool, ToolAnnotations
from orbit.github import gateway, oauth, policy
from orbit.github.config import POLICY, GitHubError, seal
from orbit.github.store import database
from github_fake import FakeGitHub
ORDER = policy.ORDER
configured_names = list(POLICY["tools"])
names = st.one_of(st.sampled_from(configured_names), st.from_regex(r"[a-z_]{1,24}", fullmatch=True))
methods = st.one_of(st.none(), st.sampled_from(["get", "create", "update", "delete", "merge", "run_workflow", "rerun_failed_jobs", "explode"]), st.text(max_size=10))
@settings(max_examples=500, deadline=None)
@given(name=names, method=methods, read_hint=st.one_of(st.none(), st.booleans()), destructive=st.one_of(st.none(), st.booleans()))
def test_tier_never_below_configuration(name, method, read_hint, destructive):
    arguments = {} if method is None else {"method": method}
    tool = Tool(name=name, inputSchema={"type": "object"}, annotations=ToolAnnotations(readOnlyHint=read_hint, destructiveHint=destructive))
    tier = policy.base_tier(tool, arguments)
    expected = policy.configured(name, arguments)
    if expected == "blocked": assert tier == "blocked"; return
    assert ORDER[tier] >= ORDER[expected]
    if name not in POLICY["tools"]: assert tier != "read", "unknown tools are never read"
    entry = POLICY["tools"].get(name)
    if isinstance(entry, dict) and method not in entry.get("methods", {}): assert tier != "read", "unknown methods are never read"
    if destructive is True: assert ORDER[tier] >= ORDER["high"]
    if read_hint is False: assert tier != "read"
@pytest.fixture
def storage(monkeypatch): monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(name=names, method=methods, visibility=st.sampled_from(["public", "private", "internal", None]), private_read=st.booleans(), branch=st.sampled_from([None, "main", "feature"]))
def test_a_public_write_inside_the_guard_window_is_always_high(storage, name, method, visibility, private_read, branch):
    with database() as db: db.execute("DELETE FROM github_private_reads")
    if private_read: policy.note_private_read("u", "ada/secret", "private")
    arguments = {"owner": "ada", "repo": "site", **({"method": method} if method else {}), **({"branch": branch} if branch else {})}
    tool = Tool(name=name, inputSchema={"type": "object"}, annotations=ToolAnnotations())
    info = {"repo": {"visibility": visibility, "defaultBranch": "main", "fullName": "ada/site"} if visibility else None}
    tier, warnings = policy.resolve("u", tool, arguments, info)
    assert ORDER[tier] >= ORDER[policy.base_tier(tool, arguments)], "tiers only go up"
    if tier not in ("read", "blocked") and visibility == "public" and private_read: assert tier == "high" and POLICY["guard"]["warning"] in warnings
    if tier not in ("read", "blocked") and name in POLICY["branchTools"] and branch == "main": assert tier == "high"
hosts = st.sampled_from(["github.com", "GITHUB.COM", "github.com.evil.example", "evil.example", "gist.github.com", "xn--github-com.test", "githubusercontent.com", "github.com@evil.example"])
@settings(max_examples=500, deadline=None)
@given(scheme=st.sampled_from(["https", "http", "HTTPS", "javascript"]), user=st.sampled_from(["", "a:b@"]), host=hosts, port=st.sampled_from(["", ":443", ":8443"]),
       path=st.text(alphabet=st.characters(min_codepoint=33, max_codepoint=126, blacklist_characters="\\@#?"), max_size=30))
def test_g16_only_github_com_https_urls_pass(scheme, user, host, port, path):
    url = f"{scheme}://{user}{host}{port}/{path}"
    result = gateway.safe_url(url)
    if result is not None:
        from urllib.parse import urlsplit
        part = urlsplit(result)
        assert part.scheme == "https" and part.hostname == "github.com" and not part.username and part.port in (None, 443), url
# ----- action state machine: approvals with right/wrong digests and typed names, head pushes, restarts, checks -----
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=st.lists(st.sampled_from(["approve", "approve_typed", "approve_wrong_typed", "approve_wrong_digest", "approve_twice", "push", "cancel", "restart", "check", "wait"]), min_size=1, max_size=10))
def test_a_merge_runs_at_most_once_never_on_a_stale_head_and_never_without_the_typed_name(monkeypatch, steps):
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    fake = FakeGitHub().install(monkeypatch)
    async def scenario():
        with database() as db:
            for table in ("github_connections", "github_actions", "github_private_reads"): db.execute(f"DELETE FROM {table}")
        fake.grants["g"] = {"refresh": None}; issued = fake._issue("g"); now = time.time()
        with database() as db:
            db.execute("INSERT INTO github_connections VALUES ('u','c','101','ada','ada',?,?,0,1,'connected',?,?)", (seal({"access_token": issued["access_token"], "refresh_token": issued["refresh_token"], "expires_at": now + 28800}), now + 28800, now, now))
        fake.repo("ada/site"); fake.pull("ada/site", 1, "Ship", sha="s0")
        prepared = (await gateway.invoke("u", "c", "merge_pull_request", {"owner": "ada", "repo": "site", "pullNumber": 1, "merge_method": "merge"}, uuid4(), intent="merge_pr"))["action"]
        pushes = 0
        for step in steps:
            try:
                if step == "approve": await gateway.approve("u", prepared["id"], prepared["digest"])
                elif step == "approve_typed": await gateway.approve("u", prepared["id"], prepared["digest"], "ada/site")
                elif step == "approve_wrong_typed": await gateway.approve("u", prepared["id"], prepared["digest"], "ada/other")
                elif step == "approve_wrong_digest": await gateway.approve("u", prepared["id"], "0" * 64, "ada/site")
                elif step == "approve_twice": await asyncio.gather(*[gateway.approve("u", prepared["id"], prepared["digest"], "ada/site") for _ in range(2)], return_exceptions=True)
                elif step == "push": pushes += 1; fake.push("ada/site", 1, f"s{pushes}")
                elif step == "cancel": gateway.cancel("u", prepared["id"])
                elif step == "restart":
                    with database() as db: db.execute("UPDATE github_actions SET process_id='old' WHERE id=? AND status='executing'", (prepared["id"],))
                elif step == "check": await gateway.check("u", prepared["id"])
                else: await asyncio.sleep(0.02)
            except GitHubError: pass
            await asyncio.sleep(0)
        await asyncio.sleep(0.05); await gateway.shutdown()
        merges = [args for name, args in fake.calls if name == "merge_pull_request"]
        assert len(merges) <= 1, "a merge ran twice"
        if merges:
            assert merges[0]["expectedHeadSha"] == "s0", "the merge is bound to the reviewed head"
            assert any(step in ("approve_typed", "approve_twice") for step in steps), "a high-tier merge never runs without the typed name"
            # The fake refuses a merge whose expectedHeadSha no longer matches, as GitHub does, so a stale head never merges.
        status = (await asyncio.to_thread(lambda: gateway.reconcile(gateway.action("u", prepared["id"]))))["status"]
        assert status in ("pending", "succeeded", "failed", "unknown", "cancelled", "expired", "executing")
    asyncio.run(scenario())
