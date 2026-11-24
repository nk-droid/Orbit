"""Notion integration (spec: .kiro/specs/notion-integration) against the fake Notion in notion_fake.py."""
import re
import asyncio
import time
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from orbit.main import app
from orbit.accounts import Account, current_account
from orbit.notion import gateway, oauth
from orbit.notion.config import seal
from orbit.notion.store import database
from notion_fake import FakeNotion
@pytest.fixture
def notion(monkeypatch):
    monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    fake = FakeNotion().install(monkeypatch)
    owner = {"uid": "alice"}
    app.dependency_overrides[current_account] = lambda: Account(uid=owner["uid"], email="orbit@example.invalid", emailVerified=True)
    with TestClient(app) as client: yield client, fake, owner
    app.dependency_overrides.clear()
def accept(client):
    status = client.get("/api/notion/status").json()
    return client.post("/api/notion/disclosure", json={"version": status["disclosure"]["version"]}).json()
def connect(client, fake, **body):
    accept(client)
    start = client.post("/api/notion/connect", json=body)
    assert start.status_code == 200, start.text
    page = client.get("/api/notion/oauth/callback", params=fake.authorize(start.json()["authorizationUrl"]))
    assert "connected" in page.text, page.text
    rows = client.get("/api/notion/status").json()["connections"]
    return rows[-1]
def tool(client, **body): return client.post("/api/notion/tool", json={"operationId": str(uuid4()), **body})
def intent(client, name, cid=None, **params): return tool(client, operation="intent", intent=name, connectionId=cid, params=params)
def wait(client, identifier):
    for _ in range(200):
        row = client.get(f"/api/notion/actions/{identifier}").json()["action"]
        if row["status"] != "executing": return row
        time.sleep(0.01)
    raise AssertionError("task did not finish")
def expire(uid, cid):
    """Makes the stored access token look expired, without touching the refresh token."""
    with database() as db:
        row = db.execute("SELECT tokens FROM notion_connections WHERE uid=? AND id=?", (uid, cid)).fetchone()
    from orbit.notion.config import unseal
    tokens = unseal(row["tokens"]); tokens["expires_at"] = time.time() - 5
    with database() as db: db.execute("UPDATE notion_connections SET tokens=? WHERE uid=? AND id=?", (seal(tokens), uid, cid))
# ----- configuration and connection -----
def test_missing_key_is_not_configured_and_calls_nothing(notion, monkeypatch):
    client, fake, _ = notion
    monkeypatch.delenv("ORBIT_GOOGLE_TOKEN_KEY")
    value = client.get("/api/notion/status").json()
    assert value["configured"] is False and value["connections"] == []
    assert tool(client, operation="intent", intent="recent").status_code == 503
    assert fake.calls == [] and fake.registrations == []
def test_connect_requires_the_disclosure(notion):
    client, fake, _ = notion
    response = client.post("/api/notion/connect", json={})
    assert response.status_code == 403 and response.json()["detail"]["code"] == "disclosure_required" and fake.registrations == []
def test_connect_discovers_registers_once_and_saves_the_workspace(notion):
    client, fake, owner = notion
    row = connect(client, fake, label="Work")
    assert row["workspaceName"] == "Acme" and row["userName"] == "Ada" and row["label"] == "Work" and row["status"] == "connected"
    url = client.post("/api/notion/connect", json={}).json()["authorizationUrl"]
    assert len(fake.registrations) == 1, "a stored registration is reused, never re-registered"
    reg = fake.registrations[0]
    assert reg["token_endpoint_auth_method"] == "none" and reg["redirect_uris"] == ["http://localhost:8000/api/notion/oauth/callback"]
    assert "code_challenge_method=S256" in url and "resource=" in url
    with database() as db:
        stored = db.execute("SELECT tokens FROM notion_connections").fetchone()["tokens"]
    # The fake issues tokens "at-<12 hex>" / "rt-<12 hex>"; Fernet text is base64url, which can contain "rt-" by chance.
    assert not re.search(r"\b(?:at|rt)-[0-9a-f]{12}\b", stored) and stored.startswith("gAAAAA"), "tokens are sealed"
    assert all("token" not in key.lower() for key in row), "tokens never reach clients"
def test_bad_state_iss_and_declines_change_nothing(notion):
    client, fake, _ = notion
    accept(client)
    start = client.post("/api/notion/connect", json={}).json()
    query = fake.authorize(start["authorizationUrl"])
    assert "expired" in client.get("/api/notion/oauth/callback", params={**query, "state": "nope"}).text
    assert "unexpected issuer" in client.get("/api/notion/oauth/callback", params={**query, "iss": "https://evil.test"}).text
    assert "expired" in client.get("/api/notion/oauth/callback", params=query).text, "the state is single use even after a failure"
    query = fake.authorize(client.post("/api/notion/connect", json={}).json()["authorizationUrl"])
    assert "guests" in client.get("/api/notion/oauth/callback", params={"state": query["state"], "error": "access_denied", "error_description": "Guests can't connect"}).text
    query = fake.authorize(client.post("/api/notion/connect", json={}).json()["authorizationUrl"])
    assert "blocked" in client.get("/api/notion/oauth/callback", params={"state": query["state"], "error": "access_denied", "error_description": "Blocked by workspace admin policy"}).text
    assert client.get("/api/notion/status").json()["connections"] == []
def test_reconnect_as_another_workspace_is_wrong_account(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    start = client.post("/api/notion/connect", json={"connectionId": row["id"]}).json()
    fake.identity.update(workspace="ws-other", workspace_name="Other")
    page = client.get("/api/notion/oauth/callback", params=fake.authorize(start["authorizationUrl"]))
    assert "same Notion workspace" in page.text
    assert [item["workspaceName"] for item in client.get("/api/notion/status").json()["connections"]] == ["Acme"]
# ----- refresh rotation -----
def test_concurrent_requests_refresh_once_and_never_replay(notion):
    client, fake, owner = notion
    row = connect(client, fake)
    expire(owner["uid"], row["id"])
    async def many(): return await asyncio.gather(*[oauth.access_token(owner["uid"], row["id"]) for _ in range(6)])
    tokens = asyncio.run(many())
    assert len(set(tokens)) == 1 and fake.refresh_calls == 1 and fake.max_in_flight == 1 and fake.replays == 0
    for _ in range(3): expire(owner["uid"], row["id"]); asyncio.run(oauth.access_token(owner["uid"], row["id"]))
    assert fake.replays == 0 and not any(state["revoked"] for state in fake.grants.values())
def test_invalid_grant_is_terminal_and_not_retried(notion):
    client, fake, owner = notion
    row = connect(client, fake)
    expire(owner["uid"], row["id"]); fake.fail_refresh = ["invalid_grant"]
    response = intent(client, "recent", row["id"])
    assert response.status_code == 401 and response.json()["detail"]["code"] == "reconnect_required"
    assert fake.refresh_calls == 1
    assert client.get("/api/notion/status").json()["connections"][0]["status"] == "reconnect_required"
    assert intent(client, "recent", row["id"]).json()["detail"]["code"] == "reconnect_required" and fake.refresh_calls == 1
def test_transient_refresh_errors_are_retried_at_most_twice(notion):
    client, fake, owner = notion
    row = connect(client, fake)
    expire(owner["uid"], row["id"]); fake.fail_refresh = ["transient", "transient", "transient"]
    response = intent(client, "recent", row["id"])
    assert response.json()["detail"]["code"] == "mcp_unavailable" and fake.refresh_calls == 3
    assert client.get("/api/notion/status").json()["connections"][0]["status"] == "connected", "a transient failure keeps the connection"
    fake.fail_refresh = ["transient"]
    assert intent(client, "recent", row["id"]).status_code == 200 and fake.refresh_calls == 5
def test_a_401_from_mcp_forces_one_refresh_and_retries(notion):
    client, fake, owner = notion
    row = connect(client, fake)
    for token in list(fake.access): fake.access.pop(token)  # Notion stopped accepting the access token, the grant is still fine
    response = intent(client, "recent", row["id"])
    assert response.status_code == 200 and response.json()["action"]["status"] == "succeeded" and fake.refresh_calls == 1
# ----- reads -----
def test_read_intents_run_at_once_and_return_cards(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    fake.page("p-1", "Launch plan")
    found = intent(client, "search", row["id"], query="launch").json()
    assert found["action"]["status"] == "succeeded" and found["card"]["kind"] == "notion_list" and found["card"]["items"][0]["title"] == "Launch plan"
    page = intent(client, "page", row["id"], pageId="p-1").json()
    assert page["card"]["kind"] == "notion_page" and page["card"]["title"] == "Launch plan" and page["card"]["untrustedData"] is True
    missing = intent(client, "page", row["id"], pageId="nope").json()
    assert missing["action"]["status"] == "failed" and missing["code"] == "no_access"
def test_intent_params_are_checked_before_any_call(notion):
    client, fake, _ = notion
    row = connect(client, fake); before = len(fake.calls)
    assert intent(client, "search", row["id"], query="x", secret="y").json()["detail"]["code"] == "invalid_params"
    assert intent(client, "trash", row["id"], pageIds=[f"p{i}" for i in range(11)]).json()["detail"]["code"] == "invalid_params"
    assert tool(client, operation="intent", intent="approve").json()["detail"]["code"] == "unknown_intent"
    assert len(fake.calls) == before
def test_rate_limits_are_reported_not_retried(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    from mcp.types import CallToolResult, TextContent
    fake.results["notion-list-recent-pages"] = CallToolResult(content=[TextContent(type="text", text="rate limited")], structuredContent={"error": {"code": "rate_limited", "retry_after_seconds": 12}}, isError=True)
    value = intent(client, "recent", row["id"]).json()
    assert value["code"] == "rate_limited" and "12 seconds" in value["message"]
    assert [name for name, _ in fake.calls].count("notion-list-recent-pages") == 1
# ----- reviews -----
def test_writes_wait_for_approval_and_run_once(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page("p-1", "Launch plan")
    pending = intent(client, "comment", row["id"], pageId="p-1", text="Copy is final").json()["action"]
    assert pending["status"] == "pending" and pending["tier"] == "write" and pending["preview"]["targets"][0]["title"] == "Launch plan"
    assert not any(name == "notion-create-comment" for name, _ in fake.calls)
    assert client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": "0" * 64}).status_code == 409
    results = [client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"]}) for _ in range(3)]
    assert all(result.status_code == 200 for result in results)
    assert wait(client, pending["id"])["status"] == "succeeded"
    assert [name for name, _ in fake.calls].count("notion-create-comment") == 1
def test_the_model_tool_has_no_approval_path(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    assert tool(client, operation="approve").status_code == 422
    assert tool(client, operation="call", toolName="notion-delete-pages", connectionId=row["id"], arguments={"page_ids": ["p-1"], "user_confirmed": True}).json()["detail"]["code"] == "backend_only_argument"
    assert tool(client, operation="intent", intent="comment", connectionId=row["id"], params={"pageId": "p", "text": "x"}, digest="a" * 64).status_code == 422
def test_high_tier_is_asked_by_voice_and_sets_user_confirmed_itself(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page("p-1", "Old spec")
    pending = intent(client, "trash", row["id"], pageIds=["p-1"]).json()["action"]
    assert pending["tier"] == "high" and "requiresTypedConfirmation" not in pending and "confirmationText" not in pending
    assert "“Old spec”" in pending["approvalPrompt"] and pending["approvalPrompt"].endswith("Should I go ahead? Say yes or no.")
    assert client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"], "via": "the model"}).status_code == 422
    assert client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"], "typedConfirmation": "Old spec"}).status_code == 422, "the typed field is gone"
    client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"], "via": "voice"})
    done = wait(client, pending["id"])
    assert done["status"] == "succeeded" and done["approvedVia"] == "voice" and fake.pages["p-1"]["in_trash"]
    sent = [args for name, args in fake.calls if name == "notion-delete-pages"]
    assert sent == [{"page_ids": ["p-1"], "user_confirmed": True}]
def test_a_page_edited_after_review_blocks_approval(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page("p-1", "Launch plan")
    pending = intent(client, "comment", row["id"], pageId="p-1", text="Done").json()["action"]
    fake.pages["p-1"]["page_last_edited_at"] = "2026-11-21T09:00:00Z"
    response = client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"]})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "review_changed"
    assert not any(name == "notion-create-comment" for name, _ in fake.calls)
def test_tiers_blocked_unknown_and_destructive(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    blocked = tool(client, operation="call", connectionId=row["id"], toolName="notion-create-file-upload", arguments={})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "unsupported_in_orbit"
    unknown = tool(client, operation="call", connectionId=row["id"], toolName="notion-create-meeting-note", arguments={}).json()["action"]
    assert unknown["tier"] == "write" and unknown["status"] == "pending"
    destructive = tool(client, operation="call", connectionId=row["id"], toolName="notion-delete-databases", arguments={}).json()["action"]
    assert destructive["tier"] == "high"
    listed = {item["name"]: item["tier"] for item in tool(client, operation="tools", connectionId=row["id"]).json()["tools"]}
    assert listed["notion-search"] == "read" and listed["notion-delete-pages"] == "high" and listed["notion-spawn-session"] == "blocked"
def test_bulk_writes_and_attendees_become_high(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    pages = [{"properties": {"title": f"Row {i}"}} for i in range(11)]
    bulk = tool(client, operation="call", connectionId=row["id"], toolName="notion-create-pages", arguments={"pages": pages}).json()["action"]
    assert bulk["tier"] == "high" and "Should I go ahead?" in bulk["approvalPrompt"]
    invite = tool(client, operation="call", connectionId=row["id"], toolName="notion-calendar-create-events", arguments={"events": [{"title": "Sync", "attendees": ["bob@other.example"]}]}).json()["action"]
    assert invite["tier"] == "high" and invite["preview"]["attendees"] == ["bob@other.example"]
def test_read_only_connection_refuses_changes(notion):
    client, fake, _ = notion
    row = connect(client, fake, readOnly=True)
    assert row["readOnly"] is True
    response = intent(client, "comment", row["id"], pageId="p-1", text="x")
    assert response.status_code == 403 and response.json()["detail"]["code"] == "read_only_connection"
    assert intent(client, "recent", row["id"]).status_code == 200
def test_shared_location_guard_after_a_private_read(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    fake.page("diary", "Diary", path=("Private",)); fake.page("team", "Team notes", path=("Engineering",))
    before = intent(client, "comment", row["id"], pageId="team", text="hi").json()["action"]
    assert before["tier"] == "write"
    intent(client, "page", row["id"], pageId="diary")
    after = intent(client, "comment", row["id"], pageId="team", text="hi").json()["action"]
    assert after["tier"] == "high" and any("private Notion pages" in warning for warning in after["preview"]["warnings"])
    private_target = intent(client, "comment", row["id"], pageId="diary", text="note to self").json()["action"]
    assert private_target["tier"] == "write", "a write that stays in a private page isn't raised"
def test_unknown_outcomes_are_checked_not_retried(notion):
    client, fake, owner = notion
    row = connect(client, fake); fake.page("p-1", "Launch plan")
    pending = intent(client, "comment", row["id"], pageId="p-1", text="Shipped").json()["action"]
    fake.pages["p-1"]["comments"].append({"text": "Shipped", "by_you": True})  # it happened, but Orbit lost the result
    with database() as db: db.execute("UPDATE notion_actions SET status='executing',process_id='old-process' WHERE id=?", (pending["id"],))
    assert client.get(f"/api/notion/actions/{pending['id']}").json()["action"]["status"] == "unknown"
    assert [name for name, _ in fake.calls].count("notion-create-comment") == 0
    checked = client.post(f"/api/notion/actions/{pending['id']}/check").json()["action"]
    assert checked["status"] == "succeeded" and checked["result"]["reconciled"] is True
def test_accounts_are_isolated(notion):
    client, fake, owner = notion
    row = connect(client, fake); fake.page("p-1", "Plan")
    pending = intent(client, "comment", row["id"], pageId="p-1", text="x").json()["action"]
    owner["uid"] = "bob"
    assert client.get(f"/api/notion/actions/{pending['id']}").status_code == 404
    assert client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"]}).status_code == 404
    assert client.get("/api/notion/status").json()["connections"] == []
def test_disconnect_revokes_and_cancels_pending_reviews(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page("p-1", "Plan")
    pending = intent(client, "comment", row["id"], pageId="p-1", text="x").json()["action"]
    result = client.post(f"/api/notion/connections/{row['id']}/disconnect").json()
    assert result["revoked"] is True and len(fake.revoked_tokens) == 1
    assert client.get(f"/api/notion/actions/{pending['id']}").json()["action"]["status"] == "cancelled"
    assert client.get("/api/notion/status").json()["connections"] == []
def test_check_connection_introspects(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    assert client.post(f"/api/notion/connections/{row['id']}/check").json()["active"] is True
    for state in fake.grants.values(): state["revoked"] = True
    value = client.post(f"/api/notion/connections/{row['id']}/check").json()
    assert value["active"] is False and value["status"] == "reconnect_required"
def test_several_workspaces_need_an_explicit_choice(notion):
    client, fake, _ = notion
    connect(client, fake)
    fake.identity.update(workspace="ws-2", workspace_name="Personal")
    connect(client, fake)
    assert intent(client, "recent").json()["detail"]["code"] == "account_selection_required"
