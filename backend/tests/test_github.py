"""GitHub integration (spec: .kiro/specs/github-integration) against the fake GitHub in github_fake.py. Edge cases G1–G18 are named."""
import asyncio
import time
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from orbit.main import app
from orbit.accounts import Account, current_account
from orbit.github import oauth
from orbit.github.config import seal, unseal
from orbit.github.store import database
from github_fake import FakeGitHub
@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    fake = FakeGitHub().install(monkeypatch)
    owner = {"uid": "alice"}
    app.dependency_overrides[current_account] = lambda: Account(uid=owner["uid"], email="orbit@example.invalid", emailVerified=True)
    with TestClient(app) as client: yield client, fake, owner
    app.dependency_overrides.clear()
def accept(client):
    status = client.get("/api/github/status").json()
    return client.post("/api/github/disclosure", json={"version": status["disclosure"]["version"]}).json()
def connect(client, fake, **body):
    accept(client)
    start = client.post("/api/github/connect", json=body)
    assert start.status_code == 200, start.text
    page = client.get("/api/github/oauth/callback", params=fake.authorize(start.json()["authorizationUrl"]))
    assert "connected" in page.text, page.text
    return client.get("/api/github/status").json()["connections"][-1]
def tool(client, **body): return client.post("/api/github/tool", json={"operationId": str(uuid4()), **body})
def intent(client, name, cid=None, **params): return tool(client, operation="intent", intent=name, connectionId=cid, params=params)
def call(client, cid, name, arguments): return tool(client, operation="call", connectionId=cid, toolName=name, arguments=arguments)
def wait(client, identifier):
    for _ in range(300):
        row = client.get(f"/api/github/actions/{identifier}").json()["action"]
        if row["status"] != "executing": return row
        time.sleep(0.01)
    raise AssertionError("task did not finish")
def approve(client, row, typed=None):
    return client.post(f"/api/github/actions/{row['id']}/approve", json={"digest": row["digest"], **({"typedConfirmation": typed} if typed is not None else {})})
def expire(uid, cid):
    with database() as db: row = db.execute("SELECT tokens FROM github_connections WHERE uid=? AND id=?", (uid, cid)).fetchone()
    tokens = unseal(row["tokens"]); tokens["expires_at"] = time.time() - 5
    with database() as db: db.execute("UPDATE github_connections SET tokens=? WHERE uid=? AND id=?", (seal(tokens), uid, cid))
# ----- configuration and accounts -----
def test_missing_app_settings_are_not_configured(github, monkeypatch):
    client, fake, _ = github
    monkeypatch.delenv("ORBIT_GITHUB_APP_CLIENT_SECRET")
    value = client.get("/api/github/status").json()
    assert value["configured"] is False and value["installUrl"] is None and value["connections"] == []
    assert intent(client, "inbox").status_code == 503 and fake.calls == []
def test_connect_needs_the_disclosure_then_pkce_and_identity(github):
    client, fake, _ = github
    assert client.post("/api/github/connect", json={}).json()["detail"]["code"] == "disclosure_required"
    row = connect(client, fake, label="Personal")
    assert row["login"] == "ada" and row["label"] == "Personal" and row["status"] == "connected"
    assert all("token" not in key.lower() for key in row)
    with database() as db: stored = db.execute("SELECT tokens FROM github_connections").fetchone()["tokens"]
    assert "ghu_" not in stored and "ghr_" not in stored
    status = client.get("/api/github/status", params={"installations": True}).json()
    assert status["installUrl"] == "https://github.test/apps/orbit-test/installations/new" and status["connections"][0]["installations"][0]["account"] == "ada"
def test_state_is_single_use_and_declines_change_nothing(github):
    client, fake, _ = github
    accept(client)
    query = fake.authorize(client.post("/api/github/connect", json={}).json()["authorizationUrl"])
    assert "expired" in client.get("/api/github/oauth/callback", params={**query, "state": "x"}).text
    assert "connected" in client.get("/api/github/oauth/callback", params=query).text
    assert "expired" in client.get("/api/github/oauth/callback", params=query).text, "a replayed state is refused"
    query = fake.authorize(client.post("/api/github/connect", json={}).json()["authorizationUrl"])
    assert "cancelled" in client.get("/api/github/oauth/callback", params={"state": query["state"], "error": "access_denied"}).text
def test_g1_reconnect_as_another_user_is_wrong_account(github):
    client, fake, _ = github
    row = connect(client, fake)
    start = client.post("/api/github/connect", json={"connectionId": row["id"]}).json()
    fake.user = {"id": 999, "login": "mallory"}
    assert "same GitHub account" in client.get("/api/github/oauth/callback", params=fake.authorize(start["authorizationUrl"])).text
    assert [item["login"] for item in client.get("/api/github/status").json()["connections"]] == ["ada"]
def test_g2_refresh_rotates_and_a_dead_refresh_token_is_terminal(github):
    client, fake, owner = github
    row = connect(client, fake)
    expire(owner["uid"], row["id"])
    async def many(): return await asyncio.gather(*[oauth.access_token(owner["uid"], row["id"]) for _ in range(5)])
    assert len(set(asyncio.run(many()))) == 1 and fake.refresh_calls == 1
    expire(owner["uid"], row["id"]); fake.fail_refresh = ["bad_refresh_token"]
    response = intent(client, "inbox", row["id"])
    assert response.json()["detail"]["code"] == "reconnect_required" and fake.refresh_calls == 2
    assert intent(client, "inbox", row["id"]).json()["detail"]["code"] == "reconnect_required" and fake.refresh_calls == 2, "never retried"
def test_g14_two_accounts_need_a_choice_and_g15_read_only(github):
    client, fake, _ = github
    row = connect(client, fake, readOnly=True)
    fake.repo("ada/site")
    assert intent(client, "comment", row["id"], repo="ada/site", number=1, body="hi").json()["detail"]["code"] == "read_only_connection"
    assert fake.headers and fake.headers[-1].get("X-MCP-Readonly") == "true"
    fake.user = {"id": 202, "login": "ada-work"}
    connect(client, fake)
    assert intent(client, "inbox").json()["detail"]["code"] == "account_selection_required"
# ----- reads -----
def test_inbox_and_headers(github):
    client, fake, _ = github
    row = connect(client, fake)
    fake.repo("ada/site"); fake.issue("ada/site", 3, "Fix login"); fake.pull("ada/site", 4, "Speed up build")
    value = intent(client, "inbox", row["id"]).json()
    titles = {item["title"] for item in value["card"]["items"]}
    assert value["card"]["kind"] == "github_list" and titles == {"Fix login", "Speed up build"}
    assert all(item["url"].startswith("https://github.com/") for item in value["card"]["items"])
    for sent in fake.headers:
        assert sent["X-MCP-Lockdown"] == "true" and "issues" in sent["X-MCP-Toolsets"] and "governance" not in sent["X-MCP-Toolsets"]
        assert not any("insiders" in key.lower() for key in sent)
def test_pr_card_has_checks_reviews_and_g17_logs_are_tailed(github):
    client, fake, _ = github
    row = connect(client, fake)
    fake.repo("ada/site"); fake.pull("ada/site", 4, "Speed up build", checks=("success", "failure", "pending"))
    pr = intent(client, "pr", row["id"], repo="ada/site", number=4).json()["card"]
    assert pr["checks"] == {"passing": 1, "failing": 1, "pending": 1} and pr["reviews"][0]["state"] == "APPROVED" and pr["base"] == "main"
    log = intent(client, "job_log", row["id"], repo="ada/site", jobId=7).json()["card"]
    assert log["text"].splitlines() == [f"line {i}" for i in range(49801, 50001)] and log["truncated"]
def test_file_reads_are_clipped(github):
    client, fake, _ = github
    row = connect(client, fake)
    fake.repo("ada/site"); fake.files[("ada/site", "main", "big.txt")] = "x" * 20000
    card = intent(client, "file", row["id"], repo="ada/site", path="big.txt").json()["card"]
    assert card["kind"] == "github_code" and len(card["text"]) <= 16001 and card["truncated"]
def test_file_content_comes_from_the_embedded_resource(github):
    """GitHub's server answers with a status line plus the file as an embedded resource; the card shows the file, also when the file is itself JSON."""
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site")
    from mcp.types import CallToolResult, EmbeddedResource, TextContent, TextResourceContents
    def read(text): return CallToolResult(content=[TextContent(type="text", text="successfully downloaded text file (SHA: abc)"), EmbeddedResource(type="resource", resource=TextResourceContents(uri="repo://ada/site/contents/f", mimeType="text/plain", text=text))], isError=False)
    fake.results["get_file_contents"] = read("# Site\n\nHello")
    card = intent(client, "file", row["id"], repo="ada/site", path="README.md").json()["card"]
    assert card["text"] == "# Site\n\nHello" and card["doc"]["blocks"]
    fake.results["get_file_contents"] = read('{"content": "not the file"}')
    assert intent(client, "file", row["id"], repo="ada/site", path="package.json").json()["card"]["text"] == '{"content": "not the file"}'
    fake.results["get_file_contents"] = read("y" * 20000)
    card = intent(client, "file", row["id"], repo="ada/site", path="big.txt").json()["card"]
    assert len(card["text"]) <= 16001 and card["truncated"]
COMMIT = {"sha": "52a1b98", "html_url": "https://github.com/ada/site/commit/52a1b98", "commit": {"message": "Fix login\n\nLong body", "author": {"name": "Ada", "email": "ada@example.invalid", "date": "2026-11-28T10:00:00Z"}}, "author": {"login": "ada"}}
def test_commits_are_listed_newest_first_with_their_titles(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site")
    from mcp.types import CallToolResult, TextContent
    import json
    rows = [COMMIT, {**COMMIT, "sha": "41b", "html_url": "https://github.com/ada/site/commit/41b", "commit": {"message": "Start", "committer": {"date": "2026-11-27T10:00:00Z"}}}]
    fake.results["list_commits"] = CallToolResult(content=[TextContent(type="text", text=json.dumps(rows))], isError=False)
    card = intent(client, "commits", row["id"], repo="ada/site", ref="main", max=5).json()["card"]
    assert fake.calls[-1] == ("list_commits", {"owner": "ada", "repo": "site", "perPage": 5, "sha": "main"})
    assert card["kind"] == "github_list" and card["title"] == "Commits · ada/site"
    assert [(item["kind"], item["title"], item["author"], item["repo"], item["updatedAt"]) for item in card["items"]] == [("commit", "Fix login", "ada", "ada/site", "2026-11-28T10:00:00Z"), ("commit", "Start", "ada", "ada/site", "2026-11-27T10:00:00Z")]
    assert "example.invalid" not in json.dumps(card)  # a list never shows commit email addresses
    fake.results["search_commits"] = {"total_count": 1, "items": [COMMIT]}
    assert intent(client, "search", row["id"], kind="commits", query="login repo:ada/site").json()["card"]["items"][0]["title"] == "Fix login"
def test_the_model_is_told_every_intent_field_and_errors_name_them(github):
    """Without the fields the model sent owner and repo separately, and the error didn't say what to send instead."""
    from orbit.github.config import INTENTS
    from orbit.intent_fields import ROOT, signature
    import json
    description = json.loads((ROOT / "shared/config/github-tool.json").read_text())["description"]
    for name, spec in INTENTS["intents"].items(): assert signature(name, spec["params"]) in description, name
    client, fake, _ = github
    row = connect(client, fake); before = len(fake.calls)
    for params in ({"repo": "ada/site", "path": "a", "depth": 1}, {"path": "a"}, {"repo": "site", "path": "a"}):
        detail = intent(client, "file", row["id"], **params).json()["detail"]
        assert detail["code"] == "invalid_params" and 'file {repo: "owner/name", path: text, ref?: text}' in detail["message"]
    assert len(fake.calls) == before
@pytest.mark.parametrize("name,given,meant", [("file", {"owner": "ada", "repo": "site", "path": "README.md", "branch": "main"}, {"owner": "ada", "repo": "site", "path": "README.md", "ref": "main"}),
    ("commits", {"repository": "ada/site", "limit": 3}, {"owner": "ada", "repo": "site", "perPage": 3}), ("search", {"kind": "code", "q": "login"}, {"query": "login", "perPage": 20})])
def test_the_field_names_models_use_mean_the_same_thing(github, name, given, meant):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site")
    assert intent(client, name, row["id"], **given).json()["action"]["arguments"] == meant
def test_discovery_lists_short_descriptions_and_one_tool_keeps_its_own(github):
    client, fake, _ = github
    row = connect(client, fake)
    fake.tools[0] = fake.tools[0].model_copy(update={"description": "word " * 250})
    listed = tool(client, operation="tools", connectionId=row["id"]).json()["tools"]
    assert max(len(item["description"]) for item in listed) <= 201
    one = tool(client, operation="tools", connectionId=row["id"], toolName=fake.tools[0].name).json()["tools"][0]
    assert len(one["description"]) == 1250 and one["inputSchema"]
def test_g3_g4_installation_and_sso_errors_surface(github):
    client, fake, _ = github
    row = connect(client, fake)
    from mcp.types import CallToolResult, TextContent
    fake.results["issue_read"] = CallToolResult(content=[TextContent(type="text", text="403 Resource not accessible by integration")], isError=True)
    value = intent(client, "issue", row["id"], repo="org/secret", number=1).json()
    assert value["code"] == "installation_required"
    fake.results["issue_read"] = CallToolResult(content=[TextContent(type="text", text="Resource protected by organization SAML enforcement. You must grant your token access (SSO).")], isError=True)
    assert intent(client, "issue", row["id"], repo="org/secret", number=2).json()["code"] == "sso_required"  # G4
# ----- tiers -----
def test_g10_g11_g12_blocked_unknown_tool_and_unknown_method(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site")
    blocked = call(client, row["id"], "delete_repository", {"owner": "ada", "repo": "site"})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "unsupported_in_orbit"
    from mcp.types import Tool
    fake.tools.append(Tool(name="brand_new_write", inputSchema={"type": "object"}))
    from orbit.github import transport
    transport._catalogs.clear()
    assert call(client, row["id"], "brand_new_write", {}).json()["action"]["tier"] == "write"
    unknown = call(client, row["id"], "issue_write", {"method": "explode", "owner": "ada", "repo": "site"}).json()["action"]
    assert unknown["tier"] == "write" and unknown["status"] == "pending"
    listed = {item["name"]: item["tier"] for item in tool(client, operation="tools", connectionId=row["id"]).json()["tools"]}
    assert listed["merge_pull_request"] == "high" and listed["issue_read"] == "write" and listed["delete_repository"] == "blocked" and listed["get_me"] == "read"
def test_g13_push_to_default_branch_is_high_with_a_diff(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site"); fake.files[("ada/site", "main", "README.md")] = "old line\n"
    pending = call(client, row["id"], "push_files", {"owner": "ada", "repo": "site", "branch": "main", "message": "docs", "files": [{"path": "README.md", "content": "new line\n"}]}).json()["action"]
    assert pending["tier"] == "high" and pending["confirmationText"] == "ada/site"
    assert "-old line" in pending["preview"]["diff"] and "+new line" in pending["preview"]["diff"]
    feature = call(client, row["id"], "push_files", {"owner": "ada", "repo": "site", "branch": "feature", "message": "docs", "files": [{"path": "README.md", "content": "x"}]}).json()["action"]
    assert feature["tier"] == "write"
    fake.protected.add("release")
    protected = call(client, row["id"], "push_files", {"owner": "ada", "repo": "site", "branch": "release", "message": "x", "files": [{"path": "a", "content": "b"}]}).json()["action"]
    assert protected["tier"] == "high"
# ----- reviews -----
def test_comment_review_runs_once_after_approval_g8(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site"); fake.issue("ada/site", 3, "Fix login")
    pending = intent(client, "comment", row["id"], repo="ada/site", number=3, body="Fixed in #4").json()["action"]
    preview = pending["preview"]
    assert pending["status"] == "pending" and preview["target"]["title"] == "Fix login" and preview["visibility"] == "public" and preview["account"] == "ada"
    assert any("public" in warning for warning in preview["warnings"])
    assert not any(name == "add_issue_comment" for name, _ in fake.calls)
    assert approve(client, {**pending, "digest": "0" * 64}).status_code == 409
    results = [approve(client, pending) for _ in range(3)]
    assert all(result.status_code == 200 for result in results)
    assert wait(client, pending["id"])["status"] == "succeeded"
    assert [name for name, _ in fake.calls].count("add_issue_comment") == 1
def test_g6_merge_with_failing_checks_needs_the_typed_repo(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site"); fake.pull("ada/site", 57, "Release", sha="sha-1", checks=("failure", "success"))
    pending = intent(client, "merge_pr", row["id"], repo="ada/site", number=57, method="squash").json()["action"]
    assert pending["tier"] == "high" and pending["preview"]["pull"]["checks"]["failing"] == 1
    assert any("Checks aren’t all passing" in warning for warning in pending["preview"]["warnings"])
    assert approve(client, pending, "site").json()["detail"]["code"] == "typed_confirmation_required"
    assert approve(client, pending).json()["detail"]["code"] == "typed_confirmation_required"
    approve(client, pending, "ada/site")
    assert wait(client, pending["id"])["status"] == "succeeded"
    sent = [args for name, args in fake.calls if name == "merge_pull_request"]
    assert sent == [{"owner": "ada", "repo": "site", "pullNumber": 57, "merge_method": "squash", "expectedHeadSha": "sha-1"}], "the reviewed head is sent to GitHub"
def test_g7_a_new_commit_after_review_blocks_the_merge(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site"); fake.pull("ada/site", 57, "Release", sha="sha-1")
    pending = intent(client, "merge_pr", row["id"], repo="ada/site", number=57, method="merge").json()["action"]
    fake.push("ada/site", 57, "sha-2")
    response = approve(client, pending, "ada/site")
    assert response.status_code == 409 and response.json()["detail"]["code"] == "review_changed" and "new commit" in response.json()["detail"]["message"]
    assert not any(name == "merge_pull_request" for name, _ in fake.calls)
def test_g5_public_write_after_a_private_read_is_high(github):
    client, fake, _ = github
    row = connect(client, fake)
    fake.repo("ada/secret", "private"); fake.issue("ada/secret", 1, "Keys"); fake.repo("ada/site"); fake.issue("ada/site", 2, "Public issue")
    before = intent(client, "comment", row["id"], repo="ada/site", number=2, body="hello").json()["action"]
    assert before["tier"] == "write"
    intent(client, "issue", row["id"], repo="ada/secret", number=1)
    after = intent(client, "comment", row["id"], repo="ada/site", number=2, body="hello").json()["action"]
    assert after["tier"] == "high" and any("private repository content" in warning for warning in after["preview"]["warnings"])
    private_write = intent(client, "comment", row["id"], repo="ada/secret", number=1, body="note").json()["action"]
    assert private_write["tier"] == "write", "a write that stays private isn't raised"
    with database() as db: stored = [dict(item) for item in db.execute("SELECT * FROM github_private_reads")]
    assert stored and set(stored[0]) == {"uid", "repo", "visibility", "read_at"}, "the guard stores no content"
def test_g9_g18_unknown_outcomes_are_checked_not_retried(github):
    client, fake, _ = github
    row = connect(client, fake); fake.repo("ada/site")
    pending = intent(client, "create_issue", row["id"], repo="ada/site", title="Login crash").json()["action"]
    with database() as db: db.execute("UPDATE github_actions SET status='executing',process_id='old',started_at=? WHERE id=?", (time.time() - 1, pending["id"]))
    fake.issues[("ada/site", 9)] = {"number": 9, "title": "Login crash", "state": "open", "updated_at": "2099-01-01T00:00:00Z", "created_at": "2099-01-01T00:00:00Z", "html_url": "https://github.com/ada/site/issues/9", "user": {"login": "ada"}}
    assert client.get(f"/api/github/actions/{pending['id']}").json()["action"]["status"] == "unknown"
    assert not any(name == "issue_write" for name, _ in fake.calls)
    checked = client.post(f"/api/github/actions/{pending['id']}/check").json()["action"]
    assert checked["status"] == "succeeded" and checked["result"]["url"] == "https://github.com/ada/site/issues/9"
    merge = None
    fake.pull("ada/site", 5, "Ship", sha="s5")
    merge = intent(client, "merge_pr", row["id"], repo="ada/site", number=5, method="merge").json()["action"]
    with database() as db: db.execute("UPDATE github_actions SET status='executing',process_id='old',started_at=? WHERE id=?", (time.time() - 1, merge["id"]))
    assert client.post(f"/api/github/actions/{merge['id']}/check").json()["action"]["status"] == "unknown", "unmerged stays unknown"
def test_accounts_are_isolated_and_disconnect_revokes(github):
    client, fake, owner = github
    row = connect(client, fake); fake.repo("ada/site"); fake.issue("ada/site", 3, "Fix")
    pending = intent(client, "comment", row["id"], repo="ada/site", number=3, body="x").json()["action"]
    owner["uid"] = "bob"
    assert client.get(f"/api/github/actions/{pending['id']}").status_code == 404 and approve(client, pending).status_code == 404
    owner["uid"] = "alice"
    result = client.post(f"/api/github/connections/{row['id']}/disconnect").json()
    assert result["revoked"] is True and len(fake.revoked) == 1
    assert client.get(f"/api/github/actions/{pending['id']}").json()["action"]["status"] == "cancelled"
def test_the_model_tool_has_no_approval_path(github):
    client, fake, _ = github
    row = connect(client, fake)
    assert tool(client, operation="approve").status_code == 422
    assert tool(client, operation="intent", intent="comment", connectionId=row["id"], params={"repo": "ada/site", "number": 1, "body": "x"}, typedConfirmation="ada/site").status_code == 422
    assert intent(client, "comment", row["id"], repo="not a repo", number=1, body="x").json()["detail"]["code"] == "invalid_params"
