"""Writes and checks shared/fixtures/github-contract.json: real /api/github responses against the fake GitHub, replayed by
web (test:github), Android (GitHubContractTest.kt) and macOS (check-github.swift). Regenerate with ORBIT_UPDATE_FIXTURES=1.
IDs, digests, timestamps and OAuth state/PKCE values are normalised so the file is stable."""
import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4
from test_github import github, accept, wait  # noqa: F401  (fixture)
from orbit.github.store import database
FIXTURE = Path(__file__).resolve().parents[2] / "shared/fixtures/github-contract.json"
def normalise(text):
    seen = {}
    def swap(prefix):
        def inner(match): return seen.setdefault((prefix, match.group(0)), f"{prefix}-{sum(1 for key in seen if key[0] == prefix) + 1}")
        return inner
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?::\d+)?", swap("id"), text)
    text = re.sub(r'(?<=")[0-9a-f]{64}(?=")', swap("digest"), text)
    text = re.sub(r'(?<="(?:createdAt|updatedAt|expiresAt)": )[0-9.]+', "1700000000.0", text)
    text = re.sub(r"(state|code_challenge)=[A-Za-z0-9_\-%]+", r"\1=normalised", text)
    text = re.sub(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ", "2026-11-22T00:00:00Z", text)
    return text
def test_github_contract_fixture(github):
    client, fake, owner = github
    steps = []
    def rec(name, method, path, body=None, expect=None, params=None):
        reply = client.request(method, path, json=body, params=params)
        if expect is not None: assert reply.status_code == expect, (name, reply.text)
        steps.append({"name": name, "request": {"method": method, "path": path, **({"body": body} if body is not None else {}), **({"params": params} if params else {})}, "status": reply.status_code, "response": reply.json()})
        return reply.json()
    def tool(name, body, expect=200): return rec(name, "POST", "/api/github/tool", {**body, "operationId": str(uuid4())}, expect)
    def intent(name, intent_name, params, expect=200, cid=None): return tool(name, {"operation": "intent", "intent": intent_name, **({"connectionId": cid} if cid else {}), "params": params}, expect)
    status = rec("status before notice", "GET", "/api/github/status", expect=200)
    rec("connect needs the notice", "POST", "/api/github/connect", {}, 403)
    rec("accept notice", "POST", "/api/github/disclosure", {"version": status["disclosure"]["version"]}, 200)
    start = rec("connect", "POST", "/api/github/connect", {"label": "Personal"}, 200)
    assert "connected" in client.get("/api/github/oauth/callback", params=fake.authorize(start["authorizationUrl"])).text
    cid = rec("status connected", "GET", "/api/github/status", expect=200, params={"installations": "true"})["connections"][0]["id"]
    fake.repo("ada/site"); fake.repo("ada/secret", "private")
    fake.issue("ada/site", 3, "Fix login"); fake.pull("ada/site", 4, "Speed up build", sha="sha-4", checks=("success", "failure"))
    fake.files[("ada/site", "main", "README.md")] = "# Site\nOld line\n"; fake.issue("ada/secret", 1, "Keys")
    intent("inbox", "inbox", {}, cid=cid)
    intent("pr with checks", "pr", {"repo": "ada/site", "number": 4}, cid=cid)
    intent("file", "file", {"repo": "ada/site", "path": "README.md"}, cid=cid)
    intent("invalid params", "comment", {"repo": "not a repo", "number": 1, "body": "x"}, 422, cid=cid)
    comment = intent("comment review", "comment", {"repo": "ada/site", "number": 3, "body": "Fixed in #4"}, cid=cid)["action"]
    rec("approve with a wrong digest", "POST", f"/api/github/actions/{comment['id']}/approve", {"digest": "0" * 64}, 409)
    rec("approve comment", "POST", f"/api/github/actions/{comment['id']}/approve", {"digest": comment["digest"]}, 200)
    wait(client, comment["id"])
    rec("comment done", "GET", f"/api/github/actions/{comment['id']}", expect=200)
    fake.issue("ada/site", 5, "Docs")
    for number in (3, 5): intent(f"parallel issue read {number}", "issue", {"repo": "ada/site", "number": number}, cid=cid)
    group = [intent(f"group review {index + 1}", "comment", {"repo": "ada/site", "number": number, "body": "Shipped"}, cid=cid)["action"] for index, number in enumerate((3, 5))]
    for index, review in enumerate(group): rec(f"group approve {index + 1}", "POST", f"/api/github/actions/{review['id']}/approve", {"digest": review["digest"]}, 200)
    for index, review in enumerate(group): wait(client, review["id"]); rec(f"group done {index + 1}", "GET", f"/api/github/actions/{review['id']}", expect=200)
    merge = intent("merge review", "merge_pr", {"repo": "ada/site", "number": 4, "method": "squash"}, cid=cid)["action"]
    rec("merge needs the typed repo", "POST", f"/api/github/actions/{merge['id']}/approve", {"digest": merge["digest"], "typedConfirmation": "site"}, 409)
    stale = intent("stale merge review", "merge_pr", {"repo": "ada/site", "number": 4, "method": "merge"}, cid=cid)["action"]
    rec("approve merge", "POST", f"/api/github/actions/{merge['id']}/approve", {"digest": merge["digest"], "typedConfirmation": "ada/site"}, 200)
    wait(client, merge["id"])
    rec("merge done", "GET", f"/api/github/actions/{merge['id']}", expect=200)
    fake.push("ada/site", 4, "sha-5")
    rec("head changed after review", "POST", f"/api/github/actions/{stale['id']}/approve", {"digest": stale["digest"], "typedConfirmation": "ada/site"}, 409)
    push = tool("push to default branch", {"operation": "call", "connectionId": cid, "toolName": "push_files", "arguments": {"owner": "ada", "repo": "site", "branch": "main", "message": "docs", "files": [{"path": "README.md", "content": "# Site\nNew line\n"}]}})["action"]
    assert push["tier"] == "high"
    intent("private read", "issue", {"repo": "ada/secret", "number": 1}, cid=cid)
    intent("public write after private read", "comment", {"repo": "ada/site", "number": 3, "body": "hello"}, cid=cid)
    issue = intent("create issue review", "create_issue", {"repo": "ada/site", "title": "Login crash"}, cid=cid)["action"]
    with database() as db: db.execute("UPDATE github_actions SET status='executing',process_id='old',started_at=? WHERE id=?", (time.time() - 1, issue["id"]))
    rec("create issue unknown", "GET", f"/api/github/actions/{issue['id']}", expect=200)
    fake.issues[("ada/site", 9)] = {"number": 9, "title": "Login crash", "state": "open", "updated_at": "2099-01-01T00:00:00Z", "created_at": "2099-01-01T00:00:00Z", "html_url": "https://github.com/ada/site/issues/9", "user": {"login": "ada"}}
    rec("check github reconciles", "POST", f"/api/github/actions/{issue['id']}/check", expect=200)
    tool("blocked tool", {"operation": "call", "connectionId": cid, "toolName": "delete_repository", "arguments": {"owner": "ada", "repo": "site"}}, 403)
    rec("pending actions", "GET", "/api/github/actions", expect=200)
    rec("read-only on", "POST", f"/api/github/connections/{cid}/read-only", {"readOnly": True}, 200)
    intent("read-only refuses changes", "comment", {"repo": "ada/site", "number": 3, "body": "x"}, 403, cid=cid)
    rec("read-only off", "POST", f"/api/github/connections/{cid}/read-only", {"readOnly": False}, 200)
    fake.user = {"id": 202, "login": "ada-work"}
    start = client.post("/api/github/connect", json={}).json()
    client.get("/api/github/oauth/callback", params=fake.authorize(start["authorizationUrl"]))
    intent("two accounts need a choice", "inbox", {}, 409)
    rec("disconnect", "POST", f"/api/github/connections/{cid}/disconnect", expect=200)
    text = normalise(json.dumps({"description": "Recorded by backend/tests/test_github_contract.py from the real /api/github routes against the fake GitHub in tests/github_fake.py (tool schemas from github-mcp-server's published README, not a live recording).",
                                 "steps": steps}, indent=1, ensure_ascii=False)) + "\n"
    codes = {step["response"].get("detail", {}).get("code") for step in steps if isinstance(step["response"].get("detail"), dict)}
    assert {"disclosure_required", "invalid_params", "review_changed", "typed_confirmation_required", "unsupported_in_orbit", "read_only_connection", "account_selection_required"} <= codes, codes
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1": FIXTURE.write_text(text)
    assert FIXTURE.exists(), "Run once with ORBIT_UPDATE_FIXTURES=1."
    assert json.loads(FIXTURE.read_text()) == json.loads(text), "The responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
