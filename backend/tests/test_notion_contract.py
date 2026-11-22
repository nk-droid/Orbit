"""Writes and checks shared/fixtures/notion-contract.json: real /api/notion responses against the fake Notion, replayed by
web (test:notion), Android (NotionContractTest.kt) and macOS (check-notion.swift). Regenerate with ORBIT_UPDATE_FIXTURES=1.
IDs, digests, timestamps, OAuth state and PKCE values are normalised so the file is stable."""
import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4
from mcp.types import CallToolResult, TextContent
from test_notion import notion, accept, wait  # noqa: F401  (fixture)
FIXTURE = Path(__file__).resolve().parents[2] / "shared/fixtures/notion-contract.json"
def normalise(text):
    seen = {}
    def swap(prefix):
        def inner(match): return seen.setdefault((prefix, match.group(0)), f"{prefix}-{sum(1 for key in seen if key[0] == prefix) + 1}")
        return inner
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", swap("id"), text)
    text = re.sub(r'(?<=")[0-9a-f]{64}(?=")', swap("digest"), text)
    text = re.sub(r'(?<="(?:createdAt|updatedAt|expiresAt)": )[0-9.]+', "1700000000.0", text)
    text = re.sub(r"(state|code_challenge)=[A-Za-z0-9_\-%]+", r"\1=normalised", text)
    return text
def test_notion_contract_fixture(notion):
    client, fake, owner = notion
    steps = []
    def rec(name, method, path, body=None, expect=None):
        reply = client.request(method, path, json=body)
        if expect is not None: assert reply.status_code == expect, (name, reply.text)
        steps.append({"name": name, "request": {"method": method, "path": path, **({"body": body} if body is not None else {})}, "status": reply.status_code, "response": reply.json()})
        return reply.json()
    def tool(name, body, expect=200): return rec(name, "POST", "/api/notion/tool", {**body, "operationId": str(uuid4())}, expect)
    def intent(name, intent_name, params, expect=200, cid=None): return tool(name, {"operation": "intent", "intent": intent_name, **({"connectionId": cid} if cid else {}), "params": params}, expect)
    status = rec("status before notice", "GET", "/api/notion/status", expect=200)
    rec("connect needs the notice", "POST", "/api/notion/connect", {}, 403)
    rec("accept notice", "POST", "/api/notion/disclosure", {"version": status["disclosure"]["version"]}, 200)
    start = rec("connect", "POST", "/api/notion/connect", {"label": "Work"}, 200)
    assert "connected" in client.get("/api/notion/oauth/callback", params=fake.authorize(start["authorizationUrl"])).text
    connections = rec("status connected", "GET", "/api/notion/status", expect=200)["connections"]
    cid = connections[0]["id"]
    fake.page("11111111-2222-4333-8444-555555555555", "Launch plan", path=("Engineering",), edited="2026-11-20T10:00:00Z")
    fake.page("66666666-7777-4888-9999-000000000000", "Old spec", path=("Engineering",), edited="2026-11-19T10:00:00Z")
    launch, old = "11111111-2222-4333-8444-555555555555", "66666666-7777-4888-9999-000000000000"
    intent("search", "search", {"query": "plan"}, cid=cid)
    intent("page", "page", {"pageId": launch}, cid=cid)
    intent("page without access", "page", {"pageId": "missing"}, cid=cid)
    fake.page("33333333-4444-4555-8666-777777777777", "Roadmap", path=("Engineering",), edited="2026-11-18T10:00:00Z")
    roadmap = "33333333-4444-4555-8666-777777777777"
    intent("pages in parallel", "pages", {"pageIds": [launch, roadmap, "missing"]}, cid=cid)
    intent("pages over the limit", "pages", {"pageIds": [f"page-{index}" for index in range(11)]}, 422, cid=cid)
    group = [intent(f"group review {index + 1}", "comment", {"pageId": page, "text": "Shipped"}, cid=cid)["action"] for index, page in enumerate((launch, old, roadmap))]
    for index, review in enumerate(group): rec(f"group approve {index + 1}", "POST", f"/api/notion/actions/{review['id']}/approve", {"digest": review["digest"], "via": "voice"}, 200)
    for index, review in enumerate(group): wait(client, review["id"]); rec(f"group done {index + 1}", "GET", f"/api/notion/actions/{review['id']}", expect=200)
    fake.results["notion-list-recent-pages"] = CallToolResult(content=[TextContent(type="text", text="rate limited")], structuredContent={"error": {"code": "rate_limited", "retry_after_seconds": 12}}, isError=True)
    intent("recent rate limited", "recent", {}, cid=cid)
    intent("invalid params", "search", {"query": "x", "secret": "y"}, 422, cid=cid)
    comment = intent("comment review", "comment", {"pageId": launch, "text": "Copy is final"}, cid=cid)["action"]
    rec("approve with a wrong digest", "POST", f"/api/notion/actions/{comment['id']}/approve", {"digest": "0" * 64}, 409)
    rec("approve comment", "POST", f"/api/notion/actions/{comment['id']}/approve", {"digest": comment["digest"], "via": "typed"}, 200)
    wait(client, comment["id"])
    rec("comment done", "GET", f"/api/notion/actions/{comment['id']}", expect=200)
    trash = intent("trash review", "trash", {"pageIds": [old]}, cid=cid)["action"]
    rec("approve trash by voice", "POST", f"/api/notion/actions/{trash['id']}/approve", {"digest": trash["digest"], "via": "voice"}, 200)
    wait(client, trash["id"])
    stale = intent("stale review", "comment", {"pageId": launch, "text": "Later"}, cid=cid)["action"]
    fake.pages[launch]["page_last_edited_at"] = "2026-11-22T12:30:00Z"
    rec("page changed after review", "POST", f"/api/notion/actions/{stale['id']}/approve", {"digest": stale["digest"]}, 409)
    tool("blocked tool", {"operation": "call", "connectionId": cid, "toolName": "notion-create-file-upload", "arguments": {}}, 403)
    tool("backend-only field", {"operation": "call", "connectionId": cid, "toolName": "notion-delete-pages", "arguments": {"page_ids": [old], "user_confirmed": True}}, 422)
    # Listing the Private section counts as a private read (shared-location guard), so it runs after the write steps.
    fake.results["notion-list-private-pages"] = {"results": [{"type": "page", "title": "Diary", "url": "https://www.notion.so/Diary-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}]}
    intent("all pages", "all_pages", {}, cid=cid)
    del fake.results["notion-list-private-pages"]
    rec("pending actions", "GET", "/api/notion/actions", expect=200)
    rec("read-only on", "POST", f"/api/notion/connections/{cid}/read-only", {"readOnly": True}, 200)
    intent("read-only refuses changes", "comment", {"pageId": launch, "text": "x"}, 403, cid=cid)
    rec("read-only off", "POST", f"/api/notion/connections/{cid}/read-only", {"readOnly": False}, 200)
    fake.identity.update(workspace="ws-2", workspace_name="Personal")
    start = client.post("/api/notion/connect", json={}).json()
    client.get("/api/notion/oauth/callback", params=fake.authorize(start["authorizationUrl"]))
    intent("two workspaces need a choice", "recent", {}, 409)
    rec("disconnect", "POST", f"/api/notion/connections/{cid}/disconnect", expect=200)
    text = normalise(json.dumps({"description": "Recorded by backend/tests/test_notion_contract.py from the real /api/notion routes against the fake Notion in tests/notion_fake.py (tool schemas from Notion's published reference, not a live recording).",
                                 "steps": steps}, indent=1, ensure_ascii=False)) + "\n"
    codes = {step["response"].get("detail", {}).get("code") for step in steps if isinstance(step["response"].get("detail"), dict)}
    assert {"disclosure_required", "invalid_params", "review_changed", "unsupported_in_orbit", "backend_only_argument", "read_only_connection", "account_selection_required"} <= codes, codes
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1": FIXTURE.write_text(text)
    assert FIXTURE.exists(), "Run once with ORBIT_UPDATE_FIXTURES=1."
    assert json.loads(FIXTURE.read_text()) == json.loads(text), "The responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
