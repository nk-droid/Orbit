"""A fake GitHub: OAuth (code exchange, rotating refresh tokens with GitHub's HTTP-200 error shape, grant revocation), the REST
endpoints Orbit's reviews read, and an MCP server built from shared/fixtures/mcp-schemas/github.json that records request headers."""
import base64
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import httpx
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from orbit.github import oauth, transport
from orbit.github.config import GitHubError
WEB, API = "https://github.test", "https://api.github.test"
FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "shared/fixtures/mcp-schemas/github.json").read_text())
def iso(seconds=None): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if seconds is None else seconds))
class FakeGitHub:
    def __init__(self, user_id=101, login="ada"):
        self.user = {"id": user_id, "login": login}
        self.codes, self.grants, self.access = {}, {}, {}
        self.refresh_calls, self.fail_refresh, self.revoked = 0, [], []
        self.expires_in = 28800
        self.calls, self.headers, self.results = [], [], {}
        self.repos = {}
        self.issues = {}   # (repo, number) -> issue
        self.pulls = {}    # (repo, number) -> pull
        self.files = {}    # (repo, branch, path) -> text
        self.comments = {} # (repo, number) -> [comment]
        self.checks = {}   # sha -> [check run]
        self.protected = set()
        self.tools = [Tool(name=row["name"], description=f"fake {row['name']}", inputSchema=row["inputSchema"],
                           annotations=ToolAnnotations(destructiveHint=True if row["name"] in ("delete_file", "delete_repository") else None)) for row in FIXTURE["tools"]]
    # ----- data -----
    def repo(self, name, visibility="public", default="main"):
        self.repos[name] = {"full_name": name, "visibility": visibility, "private": visibility != "public", "default_branch": default, "html_url": f"https://github.com/{name}", "archived": False}
    def issue(self, repo, number, title, updated="2026-11-20T10:00:00Z"):
        self.issues[(repo, number)] = {"number": number, "title": title, "state": "open", "updated_at": updated, "html_url": f"https://github.com/{repo}/issues/{number}", "user": {"login": "bob"}, "body": "Body", "labels": []}
    def pull(self, repo, number, title, sha="aaa111", checks=("success",)):
        self.pulls[(repo, number)] = {"number": number, "title": title, "state": "open", "merged": False, "merged_at": None, "draft": False, "head": {"sha": sha, "ref": "feature"},
                                      "base": {"ref": "main"}, "mergeable": True, "mergeable_state": "clean", "updated_at": "2026-11-20T10:00:00Z", "html_url": f"https://github.com/{repo}/pull/{number}"}
        self.issues[(repo, number)] = {"number": number, "title": title, "state": "open", "updated_at": "2026-11-20T10:00:00Z", "html_url": f"https://github.com/{repo}/pull/{number}", "pull_request": {}, "user": {"login": "bob"}}
        self.checks[sha] = [{"status": "completed", "conclusion": conclusion} if conclusion != "pending" else {"status": "in_progress", "conclusion": None} for conclusion in checks]
    def push(self, repo, number, sha):
        self.pulls[(repo, number)]["head"]["sha"] = sha; self.checks.setdefault(sha, [])
    # ----- OAuth and REST -----
    def handler(self, request: httpx.Request):
        url = urlsplit(str(request.url)); query = {key: value[0] for key, value in parse_qs(url.query).items()}
        form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()} if request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded") else {}
        if url.netloc == urlsplit(WEB).netloc and url.path == "/login/oauth/access_token":
            if form.get("client_secret") != "app-secret": return httpx.Response(200, json={"error": "incorrect_client_credentials"})
            if form.get("grant_type") == "refresh_token":
                self.refresh_calls += 1
                if self.fail_refresh:
                    outcome = self.fail_refresh.pop(0)
                    if outcome == "transient": return httpx.Response(502)
                    return httpx.Response(200, json={"error": outcome})
                for grant, state in self.grants.items():
                    if form.get("refresh_token") == state["refresh"]: return httpx.Response(200, json=self._issue(grant))
                return httpx.Response(200, json={"error": "bad_refresh_token"})
            entry = self.codes.pop(form.get("code"), None)
            import hashlib
            challenge = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest()).decode().rstrip("=")
            if not entry or entry != challenge: return httpx.Response(200, json={"error": "bad_verification_code"})
            grant = secrets.token_hex(4); self.grants[grant] = {"refresh": None}
            return httpx.Response(200, json=self._issue(grant))
        if url.netloc != urlsplit(API).netloc: return httpx.Response(404)
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if request.method == "DELETE" and url.path.startswith("/applications/"):
            self.revoked.append(json.loads(request.content)["access_token"]); return httpx.Response(204)
        if token not in self.access: return httpx.Response(401, json={"message": "Bad credentials"})
        path = url.path.strip("/").split("/")
        if url.path == "/user": return httpx.Response(200, json=self.user)
        if url.path == "/user/installations": return httpx.Response(200, json={"installations": [{"account": {"login": "ada", "type": "User"}, "repository_selection": "selected"}]})
        if path[0] == "repos" and len(path) >= 3:
            repo = f"{path[1]}/{path[2]}"
            if repo not in self.repos: return httpx.Response(404, json={"message": "Not Found"})
            rest = path[3:]
            if not rest: return httpx.Response(200, json=self.repos[repo])
            if rest[0] == "issues" and len(rest) == 2:
                item = self.issues.get((repo, int(rest[1]))); return httpx.Response(200, json=item) if item else httpx.Response(404)
            if rest[0] == "issues" and len(rest) == 1:
                return httpx.Response(200, json=[item for (name, _), item in self.issues.items() if name == repo and "pull_request" not in item])
            if rest[0] == "issues" and rest[2:] == ["comments"]: return httpx.Response(200, json=self.comments.get((repo, int(rest[1])), []))
            if rest[0] == "pulls" and len(rest) == 2:
                item = self.pulls.get((repo, int(rest[1]))); return httpx.Response(200, json=item) if item else httpx.Response(404)
            if rest[0] == "commits" and rest[2:] == ["check-runs"]: return httpx.Response(200, json={"check_runs": self.checks.get(rest[1], [])})
            if rest[0] == "branches": return httpx.Response(200, json={"name": rest[1], "protected": rest[1] in self.protected})
            if rest[0] == "contents":
                text = self.files.get((repo, query.get("ref"), "/".join(rest[1:])))
                if text is None: return httpx.Response(404)
                return httpx.Response(200, json={"type": "file", "sha": "blob-" + str(abs(hash(text)) % 10**8), "content": base64.b64encode(text.encode()).decode()})
        return httpx.Response(404)
    def _issue(self, grant, identity=False):
        access, refresh = "ghu_" + secrets.token_hex(6), "ghr_" + secrets.token_hex(6)
        self.grants[grant]["refresh"] = refresh; self.access[access] = grant
        return {"access_token": access, "refresh_token": refresh, "expires_in": self.expires_in, "refresh_token_expires_in": 15897600, "token_type": "bearer"}
    def authorize(self, url):
        query = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        assert query["code_challenge_method"] == "S256" and query["client_id"] == "app-client"
        code = "code-" + secrets.token_hex(4); self.codes[code] = query["code_challenge"]
        return {"code": code, "state": query["state"]}
    # ----- MCP -----
    def _result(self, value): return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))], structuredContent=value if isinstance(value, dict) else None, isError=False)
    def _error(self, text): return CallToolResult(content=[TextContent(type="text", text=text)], isError=True)
    async def call_with_token(self, token, read_only, name, arguments):
        if token not in self.access: raise GitHubError("unauthorized", "GitHub refused the connection’s token.", 401)
        self.headers.append(transport.headers(read_only)); self.calls.append((name, arguments))
        value = self.results.get(name)
        if callable(value): value = value(arguments)
        if isinstance(value, CallToolResult): return value
        if value is not None: return self._result(value)
        repo = f"{arguments.get('owner')}/{arguments.get('repo')}"
        if name in ("search_issues", "search_pull_requests"):
            pulls = name == "search_pull_requests"
            items = [item for (_, _), item in self.issues.items() if ("pull_request" in item) == pulls]
            return self._result({"total_count": len(items), "items": [{**item, "repository_url": item["html_url"].replace("https://github.com/", "https://api.github.com/repos/").rsplit("/", 2)[0]} for item in items]})
        if name == "issue_read":
            if arguments["method"] == "get": item = self.issues.get((repo, arguments["issue_number"])); return self._result(item) if item else self._error("404 Not Found")
            return self._result(self.comments.get((repo, arguments["issue_number"]), []))
        if name == "pull_request_read":
            pull = self.pulls.get((repo, arguments["pullNumber"]))
            if not pull: return self._error("404 Not Found")
            if arguments["method"] == "get": return self._result({**pull, "user": {"login": "bob"}, "body": "PR body", "labels": [{"name": "bug"}]})
            if arguments["method"] == "get_check_runs": return self._result({"check_runs": self.checks.get(pull["head"]["sha"], [])})
            if arguments["method"] == "get_reviews": return self._result([{"user": {"login": "cy"}, "state": "APPROVED"}])
            return self._result(self.comments.get((repo, arguments["pullNumber"]), []))
        if name == "get_file_contents":
            text = self.files.get((repo, arguments.get("ref") or self.repos.get(repo, {}).get("default_branch"), arguments["path"]))
            return self._result({"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode(), "html_url": f"https://github.com/{repo}/blob/main/{arguments['path']}"}) if text is not None else self._error("404 Not Found")
        if name == "get_job_logs": return CallToolResult(content=[TextContent(type="text", text="\n".join(f"line {i}" for i in range(1, 50001)))], isError=False)
        if name == "add_issue_comment":
            self.comments.setdefault((repo, arguments["issue_number"]), []).append({"user": {"login": self.user["login"]}, "body": arguments["body"], "created_at": iso(), "html_url": f"https://github.com/{repo}/issues/{arguments['issue_number']}#c"})
            self.issues[(repo, arguments["issue_number"])]["updated_at"] = iso()
            return self._result({"id": 1, "html_url": f"https://github.com/{repo}/issues/{arguments['issue_number']}#c"})
        if name == "issue_write" and arguments.get("method") == "create":
            number = 1 + max([n for (r, n) in self.issues if r == repo] or [0])
            self.issues[(repo, number)] = {"number": number, "title": arguments["title"], "state": "open", "updated_at": iso(), "created_at": iso(), "html_url": f"https://github.com/{repo}/issues/{number}", "user": {"login": self.user["login"]}}
            return self._result(self.issues[(repo, number)])
        if name == "merge_pull_request":
            pull = self.pulls[(repo, arguments["pullNumber"])]
            if arguments.get("expectedHeadSha") and arguments["expectedHeadSha"] != pull["head"]["sha"]: return self._error("409 Head branch was modified. Review and try the merge again.")
            pull.update(merged=True, merged_at=iso(), state="closed"); return self._result({"merged": True, "sha": "merge-sha"})
        if name == "push_files":
            for item in arguments["files"]: self.files[(repo, arguments["branch"], item["path"])] = item["content"]
            return self._result({"ok": True})
        return self._result({"ok": True, "tool": name})
    async def list_with_token(self, token, read_only):
        if token not in self.access: raise GitHubError("unauthorized", "GitHub refused the connection’s token.", 401)
        self.headers.append(transport.headers(read_only))
        return list(self.tools)
    def install(self, monkeypatch):
        monkeypatch.setenv("ORBIT_GITHUB_APP_CLIENT_ID", "app-client"); monkeypatch.setenv("ORBIT_GITHUB_APP_CLIENT_SECRET", "app-secret"); monkeypatch.setenv("ORBIT_GITHUB_APP_SLUG", "orbit-test")
        monkeypatch.setenv("ORBIT_GITHUB_WEB_URL", WEB); monkeypatch.setenv("ORBIT_GITHUB_API_URL", API)
        monkeypatch.setattr(oauth, "HTTP_TRANSPORT", httpx.MockTransport(self.handler))
        monkeypatch.setattr(oauth, "RETRY_DELAYS", (0.0, 0.0)); monkeypatch.setattr(oauth, "_locks", {})
        monkeypatch.setattr(transport, "call_with_token", self.call_with_token); monkeypatch.setattr(transport, "list_with_token", self.list_with_token)
        monkeypatch.setattr(transport, "_catalogs", {})
        from orbit.github import gateway
        monkeypatch.setattr(gateway, "_repos", {})
        return self
