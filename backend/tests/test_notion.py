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
def test_the_model_is_told_every_intent_field_and_errors_name_them(notion):
    """Without the fields the model sent content and parentPageId, and the error didn't say what to send instead."""
    from orbit.intent_fields import ROOT, signature
    from orbit.notion.config import INTENTS
    import json
    description = json.loads((ROOT / "shared/config/notion-tool.json").read_text())["description"]
    for name, spec in INTENTS["intents"].items(): assert signature(name, spec["params"]) in description, name
    client, fake, _ = notion
    row = connect(client, fake); before = len(fake.calls)
    for params in ({"title": "Scope", "emoji": "a"}, {"markdown": "a"}, {"title": ""}):
        detail = intent(client, "create_page", row["id"], **params).json()["detail"]
        assert detail["code"] == "invalid_params" and "create_page {title: text, markdown?: text, parentId?: text}" in detail["message"]
    assert len(fake.calls) == before
def test_discovery_lists_short_descriptions_and_one_tool_keeps_its_own(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    fake.tools[0] = fake.tools[0].model_copy(update={"description": "word " * 250})
    listed = tool(client, operation="tools", connectionId=row["id"]).json()["tools"]
    assert max(len(item["description"]) for item in listed) <= 201
    one = tool(client, operation="tools", connectionId=row["id"], toolName=fake.tools[0].name).json()["tools"][0]
    assert len(one["description"]) == 1250 and one["inputSchema"]
APP = "https://app.notion.com/p/4202d194bdff814c9665f5648b0a8fec"
def test_links_and_dates_from_the_live_server_reach_the_cards(notion):
    """Recorded 29 Nov 2026: Notion returns app.notion.com links and puts a result's edit time in `timestamp`."""
    client, fake, _ = notion
    row = connect(client, fake)
    fake.results["notion-search"] = {"results": [{"id": "4202d194-bdff-814c-9665-f5648b0a8fec", "title": "Random Page Idea", "url": APP + "?pvs=204", "type": "page", "highlight": "**Random**", "timestamp": "2026-11-22T12:58:00.000Z"}]}
    item = intent(client, "search", row["id"], query="random").json()["card"]["items"][0]
    assert item["url"] == APP + "?pvs=204" and item["lastEdited"] == "2026-11-22T12:58:00.000Z"
    fake.results["notion-fetch"] = {"metadata": {"type": "database"}, "title": "Notepad", "url": APP, "text": f'<database url="{{{{{APP}}}}}" inline="false">\nThe title of this Database is: Notepad\n</database>'}
    card = intent(client, "page", row["id"], pageId="4202d194-bdff-814c-9665-f5648b0a8fec").json()["card"]
    assert card["url"] == APP and card["doc"]["blocks"][0] == {"type": "ref", "kind": "database", "title": "Notepad", "url": APP}
GETTING, DIARY = "9742d194-bdff-83c3-8520-817819a83f87", "4202d194-bdff-814c-9665-f5648b0a8fec"
@pytest.mark.parametrize("name,params", [("create_page", {"title": "Scope", "parentId": "Missing page"}), ("comment", {"pageId": "Missing", "text": "ok"}), ("update_properties", {"pageId": "Missing", "properties": {"title": "x"}}), ("trash", {"pageIds": [GETTING, "Missing"]})])
def test_a_name_no_page_has_is_never_reviewed(notion, name, params):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "Getting Started")
    detail = intent(client, name, row["id"], **params).json()["detail"]
    assert detail["code"] == "invalid_params"
    assert client.get("/api/notion/actions").json()["actions"] == []
def test_a_page_named_by_its_title_is_found_by_orbit(notion):
    """The model sends titles where Notion needs IDs and doesn't recover from the error, so Orbit looks the page up itself (seen live, 29 Nov 2026)."""
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "👋 Getting Started"); fake.page(DIARY, "Diary")
    page = intent(client, "page", row["id"], pageId="getting started").json()
    assert page["action"]["arguments"] == {"id": GETTING} and "Getting Started" in page["card"]["title"]
    assert [item["id"] for item in intent(client, "pages", row["id"], pageIds=["Diary", "Getting Started"]).json()["card"]["items"]] == [DIARY, GETTING]
    made = intent(client, "create_page", row["id"], title="Scope", parentId="Diary").json()["action"]
    assert made["status"] == "pending" and made["arguments"]["parent"] == {"page_id": DIARY} and made["preview"]["targets"][0]["title"] == "Diary"
    assert intent(client, "comment", row["id"], pageId="Diary", text="ok").json()["action"]["arguments"]["page_id"] == DIARY
    assert intent(client, "trash", row["id"], pageIds=["Diary"]).json()["action"]["arguments"]["page_ids"] == [DIARY]
def test_an_invented_link_falls_back_to_the_name_in_it(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "Getting Started")
    page = intent(client, "page", row["id"], pageId="https://www.notion.so/Getting-Started-a5a67b5e003d42e2a16d8a4362d29497").json()
    assert page["action"]["arguments"] == {"id": GETTING}
def test_a_real_id_or_link_is_used_as_is_without_a_lookup(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "Getting Started"); before = len(fake.calls)
    intent(client, "page", row["id"], pageId=GETTING)
    assert fake.calls[before:] == [("notion-fetch", {"id": GETTING})]
def test_two_pages_with_one_name_are_never_guessed_between(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "Notes"); fake.page(DIARY, "Notes")
    for name, params in (("page", {"pageId": "Notes"}), ("trash", {"pageIds": ["Notes"]})):
        detail = intent(client, name, row["id"], **params).json()["detail"]
        assert detail["code"] == "invalid_params" and GETTING in detail["message"] and DIARY in detail["message"]
    assert client.get("/api/notion/actions").json()["actions"] == []
def test_a_near_name_offers_the_real_ones_and_is_not_assumed(notion):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(GETTING, "Random Page Idea")
    detail = intent(client, "comment", row["id"], pageId="Random Page", text="ok").json()["detail"]
    assert detail["code"] == "invalid_params" and "Random Page Idea" in detail["message"] and GETTING in detail["message"]
@pytest.mark.parametrize("given", ["Notepad", "https://www.notion.so/Notepad-a5a67b5e003d42e2a16d8a4362d29497", "f372d194-bdff-831f-b008-81c859aaa2d8"])
def test_a_database_is_read_by_name_link_or_id(notion, given):
    client, fake, _ = notion
    row = connect(client, fake); real = "f372d194-bdff-831f-b008-81c859aaa2d8"
    fake.results["notion-search"] = {"results": [{"id": real, "title": "Notepad", "type": "database"}]}
    from mcp.types import CallToolResult, TextContent
    missing = CallToolResult(content=[TextContent(type="text", text='{"code":"object_not_found"}')], isError=True)
    fake.results["notion-fetch"] = lambda a: DATABASE if a["id"] == real else missing
    fake.results["notion-query-data-sources"] = {"results": [{"Name": "Row one", "url": APP}]}
    card = intent(client, "query_database", row["id"], dataSourceUrl=given).json()["card"]
    assert card["items"][0]["title"] == "Row one"
    assert fake.calls[-1][1]["data"]["data_source_url"] == "collection://d5e2d194-bdff-8227-bb96-87524c78dcc4"
@pytest.mark.parametrize("name,given,meant", [
    ("create_page", {"title": "Scope", "content": ["scope", "numbers"], "parentPageId": DIARY}, {"pages": [{"properties": {"title": "Scope"}, "content": "scope\nnumbers"}], "parent": {"page_id": DIARY}}),
    ("create_page", {"title": "Scope", "content": [{"type": "paragraph", "text": "scope"}, {"type": "paragraph", "text": "rate card"}]}, {"pages": [{"properties": {"title": "Scope"}, "content": "scope\nrate card"}], "creation_mode": "draft"}),
    ("page", {"id": DIARY}, {"id": DIARY}), ("search", {"q": "diary"}, {"query": "diary"}), ("comment", {"page_id": DIARY, "comment": "ok"}, {"page_id": DIARY, "markdown": "ok"}), ("trash", {"pageId": DIARY}, {"page_ids": [DIARY]})])
def test_the_field_names_models_use_mean_the_same_thing(notion, name, given, meant):
    client, fake, _ = notion
    row = connect(client, fake); fake.page(DIARY, "Diary")
    assert intent(client, name, row["id"], **given).json()["action"]["arguments"] == meant
def test_two_names_for_one_field_are_refused_not_chosen_between(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    assert intent(client, "create_page", row["id"], title="Scope", markdown="a", content="b").json()["detail"]["code"] == "invalid_params"
    assert intent(client, "create_page", row["id"], title="Scope", content="a", body="b").json()["detail"]["code"] == "invalid_params"
def test_a_read_with_a_title_says_to_search_for_the_id(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    from mcp.types import CallToolResult, TextContent
    body = '{"name":"APIResponseError","code":"validation_error","status":400,"body":"{\\"message\\":\\"Supplied identifier must be a Notion page ID, database ID, data source ID, or URL\\"}"}'
    fake.results["notion-fetch"] = CallToolResult(content=[TextContent(type="text", text=body)], isError=True)
    value = intent(client, "page", row["id"], pageId="Random Page Idea").json()
    assert value["code"] == "invalid_params" and "intent=search" in value["message"]
def test_query_database_wraps_its_request_and_names_rows(notion):
    """The live tool takes one `data` object; the old flat arguments no longer match its schema."""
    client, fake, _ = notion
    row = connect(client, fake)
    fake.results["notion-query-data-sources"] = {"results": [{"Created time": "2026-11-22T11:47:26.523Z", "Task": "Ship", "url": APP}], "has_more": False}
    value = intent(client, "query_database", row["id"], dataSourceUrl="collection://d5e2d194-bdff-8227-bb96-87524c78dcc4").json()
    assert fake.calls[-1] == ("notion-query-data-sources", {"data": {"mode": "rows", "data_source_url": "collection://d5e2d194-bdff-8227-bb96-87524c78dcc4", "limit": 50}})
    assert value["card"]["items"][0]["title"] == "Ship" and value["card"]["items"][0]["url"] == APP
def test_a_page_without_comments_says_so(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    fake.results["notion-get-comments"] = {"suggested_edits_status": "upgrade_required"}
    card = intent(client, "comments", row["id"], pageId="p-1").json()["card"]
    assert card["comments"] == [] and card["markdown"] == "No comments on this page."
DATABASE = {"metadata": {"type": "database"}, "title": "Notepad", "url": APP, "text": '<database url="{{' + APP + '}}">\n<data-sources>\n<data-source url="{{collection://d5e2d194-bdff-8227-bb96-87524c78dcc4}}">\n<data-source-state>\n{"name":"Notepad","schema":{"Created time":{"description":"","name":"Created time","type":"created_time"},"Name":{"description":"","name":"Name","type":"title"}},"url":"collection://d5e2d194-bdff-8227-bb96-87524c78dcc4"}\n</data-source-state>'}
def test_a_page_created_in_a_database_becomes_a_row_with_its_title_column(notion):
    client, fake, _ = notion
    row = connect(client, fake)
    fake.results["notion-fetch"] = DATABASE
    made = intent(client, "create_page", row["id"], title="Scope", markdown="a", parentId="f372d194-bdff-831f-b008-81c859aaa2d8").json()["action"]
    assert made["arguments"] == {"pages": [{"properties": {"Name": "Scope"}, "content": "a"}], "parent": {"data_source_id": "collection://d5e2d194-bdff-8227-bb96-87524c78dcc4"}}
    fake.results["notion-fetch"] = {**DATABASE, "text": DATABASE["text"] + "{{collection://aaaaaaaa-bdff-8227-bb96-87524c78dcc4}}"}
    detail = intent(client, "create_page", row["id"], title="Scope", parentId="f372d194-bdff-831f-b008-81c859aaa2d8").json()["detail"]
    assert detail["code"] == "invalid_params" and "collection://aaaaaaaa" in detail["message"]
def test_a_finished_change_has_a_link_and_a_sentence(notion):
    """Recorded 22 Nov 2026: a created page comes back as pages[0].url. The card used to show only raw JSON."""
    client, fake, _ = notion
    row = connect(client, fake); fake.page(DIARY, "Diary")
    fake.results["notion-create-pages"] = {"pages": [{"id": GETTING, "url": APP + "?pvs=204", "properties": {"title": "Scope"}}]}
    pending = intent(client, "create_page", row["id"], title="Scope", markdown="a").json()["action"]
    client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"]})
    done = wait(client, pending["id"])
    assert done["status"] == "succeeded" and done["result"]["url"] == APP + "?pvs=204" and done["result"]["message"] == "Created in Notion."
    pending = intent(client, "comment", row["id"], pageId=DIARY, text="ok").json()["action"]
    client.post(f"/api/notion/actions/{pending['id']}/approve", json={"digest": pending["digest"]})
    done = wait(client, pending["id"])
    assert done["result"]["url"] == f"https://www.notion.so/{DIARY.replace('-', '')}" and done["result"]["message"] == "Done in Notion."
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
