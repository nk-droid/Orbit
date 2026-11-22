"""A fake Notion: the OAuth authorization server (discovery, registration, rotating refresh tokens that revoke the whole
grant on replay, introspection, revocation) and the MCP server (tools from shared/fixtures/mcp-schemas/notion.json, pages that can change)."""
import asyncio
import base64
import hashlib
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import httpx
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from orbit.notion import oauth, transport
from orbit.notion.config import NotionError
BASE = "https://mcp.notion.test"
FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "shared/fixtures/mcp-schemas/notion.json").read_text())
class FakeNotion:
    def __init__(self, workspace="ws-1", user="user-1", workspace_name="Acme", user_name="Ada"):
        self.identity = {"workspace": workspace, "user": user, "workspace_name": workspace_name, "user_name": user_name}
        self.registrations, self.codes, self.grants, self.access = [], {}, {}, {}
        self.refresh_calls = 0; self.refresh_in_flight = 0; self.max_in_flight = 0
        self.replays = 0; self.fail_refresh = []  # queue of "transient" | "invalid_grant" for the next refreshes
        self.revoked_tokens, self.introspections = [], 0
        self.expires_in = 3600
        self.calls = []  # (name, arguments)
        self.results = {}  # tool name -> callable(arguments) | value
        self.pages = {}
        self.tools = [Tool(name=row["name"], description=f"fake {row['name']}", inputSchema=row["inputSchema"],
                           annotations=ToolAnnotations(readOnlyHint=row["readOnly"], destructiveHint=row["destructive"])) for row in FIXTURE["tools"]]
    # ----- pages -----
    def page(self, identifier, title, path=("Team space",), edited="2026-11-20T10:00:00Z"):
        self.pages[identifier] = {"id": identifier, "title": title, "path": list(path), "page_last_edited_at": edited, "url": f"https://www.notion.so/{identifier.replace('-', '')}", "in_trash": False, "comments": []}
        return self.pages[identifier]
    # ----- authorization server -----
    def handler(self, request: httpx.Request):
        url = urlsplit(str(request.url)); form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()} if request.content and request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded") else {}
        if url.path == "/mcp": return httpx.Response(401, headers={"WWW-Authenticate": f'Bearer realm="OAuth", resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp", scope="default"'})
        if url.path == "/.well-known/oauth-protected-resource/mcp": return httpx.Response(200, json={"resource": BASE + "/mcp", "authorization_servers": [BASE]})
        if url.path == "/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={"issuer": BASE, "authorization_endpoint": BASE + "/authorize", "token_endpoint": BASE + "/token", "registration_endpoint": BASE + "/register",
                                             "revocation_endpoint": BASE + "/token", "introspection_endpoint": BASE + "/introspect", "code_challenge_methods_supported": ["S256"]})
        if url.path == "/register":
            body = json.loads(request.content); self.registrations.append(body)
            return httpx.Response(201, json={"client_id": f"client-{len(self.registrations)}", "token_endpoint_auth_method": "none", **body})
        if url.path == "/introspect":
            self.introspections += 1
            grant = self.access.get(form.get("token"))
            return httpx.Response(200, json={"active": bool(grant and not self.grants[grant]["revoked"])})
        if url.path == "/token":
            kind = form.get("grant_type")
            if kind is None:  # revocation
                self.revoked_tokens.append(form.get("token")); return httpx.Response(200)
            if form.get("resource") != BASE + "/mcp": return httpx.Response(400, json={"error": "invalid_target"})
            if kind == "authorization_code":
                entry = self.codes.pop(form.get("code"), None)
                challenge = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).decode().rstrip("=")
                if not entry or entry["challenge"] != challenge or entry["client_id"] != form.get("client_id"): return httpx.Response(400, json={"error": "invalid_grant"})
                grant = secrets.token_hex(4)
                self.grants[grant] = {"current": None, "previous": None, "revoked": False}
                return httpx.Response(200, json=self._issue(grant, identity=True))
            if kind == "refresh_token":
                return self._refresh(form.get("refresh_token"))
        return httpx.Response(404)
    def _issue(self, grant, identity=False):
        access, refresh = "at-" + secrets.token_hex(6), "rt-" + secrets.token_hex(6)
        state = self.grants[grant]; state["previous"], state["current"] = state["current"], refresh
        self.access[access] = grant
        body = {"access_token": access, "refresh_token": refresh, "token_type": "bearer", "expires_in": self.expires_in}
        if identity: body.update({"user_id": self.identity["user"], "workspace_id": self.identity["workspace"]})
        return body
    def _refresh(self, token):
        self.refresh_calls += 1
        if self.fail_refresh:
            outcome = self.fail_refresh.pop(0)
            if outcome == "transient": return httpx.Response(503, json={"error": "temporarily_unavailable"})
            if outcome == "invalid_grant": return httpx.Response(400, json={"error": "invalid_grant"})
        for grant, state in self.grants.items():
            if state["revoked"]: continue
            if token in (state["current"], state["previous"]): return httpx.Response(200, json=self._issue(grant))
            if token in state.get("retired", set()):
                self.replays += 1; state["revoked"] = True  # replaying a rotated-away token revokes the whole grant
                return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(400, json={"error": "invalid_grant"})
    def authorize(self, url):
        """The user approving in the browser: returns the callback query Notion would send."""
        query = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        assert query["code_challenge_method"] == "S256" and query["resource"] == BASE + "/mcp" and query["response_type"] == "code"
        code = "code-" + secrets.token_hex(6)
        self.codes[code] = {"challenge": query["code_challenge"], "client_id": query["client_id"]}
        return {"code": code, "state": query["state"], "iss": BASE}
    # ----- MCP server -----
    def _active(self, token):
        grant = self.access.get(token)
        if not grant or self.grants[grant]["revoked"]: raise NotionError("unauthorized", "Notion refused the connection’s token.", 401)
    async def call_with_token(self, token, name, arguments):
        self._active(token); self.calls.append((name, arguments))
        if name == "notion-get-self":
            return self._result({"workspace": {"id": self.identity["workspace"], "name": self.identity["workspace_name"]}, "user": {"type": "person", "id": self.identity["user"], "name": self.identity["user_name"]}})
        value = self.results.get(name)
        if callable(value): value = value(arguments)
        if isinstance(value, CallToolResult): return value
        if value is not None: return self._result(value)
        if name == "notion-fetch":
            page = self.pages.get(arguments.get("id"))
            if not page: return CallToolResult(content=[TextContent(type="text", text="page_not_found")], structuredContent={"error": {"code": "page_not_found"}}, isError=True)
            return self._result({key: value for key, value in page.items() if key != "comments"})
        if name == "notion-get-comments":
            page = self.pages.get(arguments.get("page_id"), {"comments": []})
            return self._result({"comments": page["comments"]})
        if name == "notion-create-comment":
            page = self.pages[arguments["page_id"]]; page["comments"].append({"text": arguments["markdown"], "by_you": True})
            page["page_last_edited_at"] = "2026-11-22T12:00:00Z"
            return self._result({"id": f"comment-{len(page['comments'])}"})
        if name == "notion-delete-pages":
            if arguments.get("user_confirmed") is not True: return CallToolResult(content=[TextContent(type="text", text="confirm first")], isError=True)
            for identifier in arguments["page_ids"]: self.pages[identifier]["in_trash"] = True
            return self._result({"trashed": arguments["page_ids"]})
        if name == "notion-search":
            return self._result({"results": [{key: page[key] for key in ("id", "title", "url", "path")} for page in self.pages.values() if arguments.get("query", "").lower() in page["title"].lower()]})
        if name == "notion-list-private-pages": return self._result({"results": [{"id": "p", "title": "Diary", "url": "https://www.notion.so/p", "type": "page"}]})
        return self._result({"ok": True, "tool": name})
    def _result(self, value): return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))], structuredContent=value, isError=False)
    async def list_tools(self, token): self._active(token); return list(self.tools)
    def install(self, monkeypatch):
        monkeypatch.setenv("ORBIT_NOTION_MCP_URL", BASE + "/mcp")
        monkeypatch.setattr(oauth, "HTTP_TRANSPORT", httpx.MockTransport(self.handler))
        monkeypatch.setattr(oauth, "RETRY_DELAYS", (0.0, 0.0))
        monkeypatch.setattr(oauth, "_discovery", {}); monkeypatch.setattr(oauth, "_locks", {})
        monkeypatch.setattr(transport, "call_with_token", self.call_with_token)
        monkeypatch.setattr(transport, "_list", self.list_tools)
        monkeypatch.setattr(transport, "_catalogs", {})
        # Slow refreshes so concurrent requests genuinely overlap.
        original = oauth._refresh_request
        fake = self
        async def tracked(meta, registration, token):
            fake.refresh_in_flight += 1; fake.max_in_flight = max(fake.max_in_flight, fake.refresh_in_flight)
            try:
                await asyncio.sleep(0.01)
                return await original(meta, registration, token)
            finally: fake.refresh_in_flight -= 1
        monkeypatch.setattr(oauth, "_refresh_request", tracked)
        # Retire tokens two rotations old, so a replay of them is detectable.
        issue = self._issue
        def issue_and_retire(grant, identity=False):
            state = self.grants[grant]
            retired = state.setdefault("retired", set())
            if state["previous"]: retired.add(state["previous"])
            return issue(grant, identity)
        self._issue = issue_and_retire
        return self
