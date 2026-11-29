"""Curated GitHub intents (spec §5.4): simple parameters → GitHub tools, plus card shaping for reads (lists ≤ 20, bodies ≤ 4000,
files ≤ 16,000 characters, logs = last 200 lines). Some reads combine several tool calls; each is its own read action."""
from orbit import richtext
from orbit.intent_fields import explain, normalise
import re
from urllib.parse import quote, urlsplit
from .config import INTENTS, POLICY, GitHubError, web_base
from . import gateway
L = POLICY["limits"]
REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$")
VERBS = {"APPROVE": "Approve", "REQUEST_CHANGES": "Request changes on", "COMMENT": "Review"}
SEARCH_TOOLS = {"code": "search_code", "issues": "search_issues", "prs": "search_pull_requests", "repos": "search_repositories", "commits": "search_commits", "users": "search_users"}
ALIASES = {"repository": "repo", "full_name": "repo", "fullName": "repo", "q": "query", "limit": "max", "count": "max", "perPage": "max", "per_page": "max", "branch": "ref", "sha": "ref", "file": "path", "filePath": "path", "filename": "path",
           "issue_number": "number", "issueNumber": "number", "pull_number": "number", "pullNumber": "number", "text": "body", "comment": "body", "job_id": "jobId", "run_id": "runId"}
def understood(name, params):
    """The fields models send for the same thing: owner and repo apart, q, branch, limit (seen live, 29 Nov 2026)."""
    spec = INTENTS["intents"].get(name)
    if spec is None: return params
    if isinstance(params.get("owner"), str) and "repo" in spec["params"]:
        rest = {key: value for key, value in params.items() if key not in ("owner", "repo", "name")}
        repo = params.get("repo") or params.get("repository") or params.get("name")
        if isinstance(repo, str) and repo: rest.pop("repository", None); params = {**rest, "repo": repo if "/" in repo else f"{params['owner']}/{repo}"}
    return normalise(params, spec, ALIASES)
def check(name, params):
    spec = INTENTS["intents"].get(name)
    if spec is None: raise GitHubError("unknown_intent", "Unknown GitHub intent. Use one of: " + ", ".join(INTENTS["intents"]), 422)
    def bad(message): return GitHubError("invalid_params", explain(message, name, spec), 422)
    extra = sorted(set(params) - set(spec["params"]) - {"connectionId"})
    if extra: raise bad(f"Unsupported fields for {name}: {', '.join(extra)}.")
    for key, rule in spec["params"].items():
        value = params.get(key)
        if value is None:
            if rule.get("required"): raise bad(f"{name} needs {key}.")
            continue
        kind = rule.get("type")
        if "enum" in rule and value not in rule["enum"]: raise bad(f"{key} must be one of {', '.join(rule['enum'])}.")
        if kind == "repo" and (not isinstance(value, str) or not REPO.match(value)): raise bad(f"{key} must be owner/name.")
        if kind == "string" and (not isinstance(value, str) or not value.strip() or len(value) > rule.get("max", 300)): raise bad(f"{key} must be text of at most {rule.get('max', 300)} characters.")
        if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool) or value < rule.get("min", 1) or value > rule.get("max", 10**12)): raise bad(f"{key} must be a whole number" + (f" up to {rule['max']}." if "max" in rule else "."))
        if kind == "boolean" and not isinstance(value, bool): raise bad(f"{key} must be true or false.")
        if kind == "array" and (not isinstance(value, list) or len(value) > rule.get("max", 20) or not all(isinstance(item, str) and 0 < len(item) <= 100 for item in value)): raise bad(f"{key} must be a list of at most {rule.get('max', 20)} names.")
    return spec
def _split(repo): owner, name = repo.split("/", 1); return {"owner": owner, "repo": name}
def _state(value): return {"open": "is:open", "closed": "is:closed"}.get(value or "open", "")
def plan(name, p):
    """[(tool, arguments)] for reads, or one (tool, arguments, summary) for writes."""
    if name == "inbox": return [("search_pull_requests", {"query": "is:open is:pr archived:false review-requested:@me"}), ("search_issues", {"query": "is:open archived:false assignee:@me"}), ("search_issues", {"query": "is:open archived:false mentions:@me"})]
    if name == "my_prs":
        role = {"author": "author:@me", "review_requested": "review-requested:@me", "assigned": "assignee:@me"}[p.get("role") or "author"]
        return [("search_pull_requests", {"query": f"is:pr {_state(p.get('state'))} {role}".replace("  ", " ").strip()})]
    if name == "my_issues":
        role = {"author": "author:@me", "assigned": "assignee:@me", "mentioned": "mentions:@me"}[p.get("role") or "assigned"]
        return [("search_issues", {"query": f"is:issue {_state(p.get('state'))} {role}".replace("  ", " ").strip()})]
    if name == "repo": return [("search_repositories", {"query": f"repo:{p['repo']}"})]
    if name == "issue": return [("issue_read", {"method": "get", **_split(p["repo"]), "issue_number": p["number"]}), ("issue_read", {"method": "get_comments", **_split(p["repo"]), "issue_number": p["number"]})]
    if name == "pr":
        extra = {"diff": "get_diff", "files": "get_files", "checks": "get_check_runs", "reviews": "get_reviews"}
        methods = ["get", "get_check_runs", "get_reviews", "get_comments"] + ([extra[p["include"]]] if p.get("include") and extra[p["include"]] not in ("get_check_runs", "get_reviews") else [])
        return [("pull_request_read", {"method": method, **_split(p["repo"]), "pullNumber": p["number"]}) for method in methods]
    if name == "ci":
        args = {"method": "list_workflow_runs", **_split(p["repo"]), "perPage": 10}
        if p.get("ref"): args["workflow_runs_filter"] = {"branch": p["ref"]}
        return [("actions_list", args)]
    if name == "job_log": return [("get_job_logs", {**_split(p["repo"]), "job_id": p["jobId"], "return_content": True, "tail_lines": min(p.get("tailLines") or L["logLines"], L["logLines"])})]
    if name == "file": return [("get_file_contents", {**_split(p["repo"]), "path": p["path"], **({"ref": p["ref"]} if p.get("ref") else {})})]
    if name == "commits": return [("list_commits", {**_split(p["repo"]), "perPage": min(p.get("max") or 10, L["listItems"]), **({"sha": p["ref"]} if p.get("ref") else {})})]
    if name == "search": return [(SEARCH_TOOLS[p["kind"]], {"query": p["query"], "perPage": min(p.get("max") or L["listItems"], L["listItems"])})]
    if name == "create_issue":
        return ("issue_write", {"method": "create", **_split(p["repo"]), "title": p["title"], **{key: p[key] for key in ("body", "labels", "assignees") if p.get(key)}}, f"Open an issue in {p['repo']}: “{p['title']}”.")
    if name == "comment": return ("add_issue_comment", {**_split(p["repo"]), "issue_number": p["number"], "body": p["body"]}, f"Comment on #{p['number']} in {p['repo']}.")
    if name == "review_pr":
        event = {"approve": "APPROVE", "request_changes": "REQUEST_CHANGES", "comment": "COMMENT"}[p["event"]]
        return ("pull_request_review_write", {"method": "create", **_split(p["repo"]), "pullNumber": p["number"], "event": event, **({"body": p["body"]} if p.get("body") else {})},
                f"{VERBS[event]} pull request #{p['number']} in {p['repo']}.")
    if name == "merge_pr": return ("merge_pull_request", {**_split(p["repo"]), "pullNumber": p["number"], "merge_method": p["method"]}, f"Merge pull request #{p['number']} in {p['repo']} with {p['method']}.")
    if name == "rerun":
        method = "rerun_failed_jobs" if p.get("failedOnly") else "rerun_workflow_run"
        return ("actions_run_trigger", {"method": method, **_split(p["repo"]), "run_id": p["runId"]}, f"Re-run {'the failed jobs of ' if p.get('failedOnly') else ''}workflow run {p['runId']} in {p['repo']}.")
    raise GitHubError("unknown_intent", "Unknown GitHub intent.", 422)
def _clip(value, limit): return value if not isinstance(value, str) or len(value) <= limit else value[:limit] + "…"
def _repo_from(item):
    for key in ("repository_url", "html_url", "url"):
        url = item.get(key)
        if isinstance(url, str):
            path = urlsplit(url).path.strip("/").split("/")
            if path[:1] == ["repos"]: path = path[1:]
            if len(path) >= 2: return f"{path[0]}/{path[1]}"
    repo = item.get("repository")
    return repo.get("full_name") if isinstance(repo, dict) else None
def _items(data):
    if isinstance(data, list): return data
    for key in ("items", "issues", "pull_requests", "results", "workflow_runs", "comments", "reviews", "check_runs", "files"):
        if isinstance((data or {}).get(key), list): return data[key]
    return []
def _entry(item):
    if isinstance(item.get("commit"), dict) and item.get("sha"):  # list_commits and search_commits: the message's first line; never the author's email
        commit, who = item["commit"], item.get("author")
        when = next((part["date"] for key in ("committer", "author") if isinstance(part := commit.get(key), dict) and part.get("date")), None)
        return {"kind": "commit", "repo": _repo_from(item), "number": None, "title": _clip((str(commit.get("message") or "").strip().splitlines() or [""])[0], 300), "state": None,
                "author": who.get("login") if isinstance(who, dict) else None, "updatedAt": when, "url": gateway.safe_url(item.get("html_url"))}
    user = item.get("user") or item.get("author") or {}
    return {"kind": "pr" if "pull_request" in item or item.get("merged_at") is not None or "/pull/" in str(item.get("html_url", "")) else "issue" if "number" in item else item.get("type") or "item",
            "repo": _repo_from(item), "number": item.get("number"), "title": _clip(str(item.get("title") or item.get("full_name") or item.get("name") or item.get("path") or item.get("login") or ""), 300),
            "state": item.get("state"), "author": user.get("login") if isinstance(user, dict) else None, "updatedAt": item.get("updated_at"), "url": gateway.safe_url(item.get("html_url"))}
def card(name, params, values):
    """Card data for a read intent from its read results, in plan order."""
    datas = [gateway.parse(value) for value in values]
    if name in ("inbox", "my_prs", "my_issues", "search", "commits"):
        seen, items = set(), []
        for data in datas:
            for item in _items(data):
                if not isinstance(item, dict): continue
                entry = _entry(item)
                key = entry["url"] or (entry["repo"], entry["number"], entry["title"])
                if key in seen: continue
                seen.add(key); items.append(entry)
        items.sort(key=lambda item: item.get("updatedAt") or "", reverse=True)
        cap = min(params.get("max") or L["listItems"], L["listItems"])
        return {"kind": "github_list", "intent": name, **({"title": f"Commits · {params['repo']}"} if name == "commits" else {}), "items": items[:cap], "untrustedData": True}
    if name == "repo":
        item = next((entry for entry in _items(datas[0]) if isinstance(entry, dict)), {}) if datas else {}
        return {"kind": "github_item", "itemKind": "repo", "repo": item.get("full_name") or params["repo"], "title": item.get("full_name") or params["repo"], "body": _clip(str(item.get("description") or ""), L["body"]), "bodyDoc": richtext.from_markdown(str(item.get("description") or ""), github_repo=item.get("full_name") or params["repo"]),
                "visibility": item.get("visibility") or ("private" if item.get("private") else "public" if item else None), "stars": item.get("stargazers_count"), "defaultBranch": item.get("default_branch"),
                "url": gateway.safe_url(item.get("html_url")), "untrustedData": True}
    if name in ("issue", "pr"):
        main = datas[0] if datas and isinstance(datas[0], dict) else {}
        value = {"kind": "github_item", "itemKind": name, "repo": params["repo"], "number": params["number"], "title": _clip(str(main.get("title") or f"#{params['number']}"), 300), "state": main.get("state"),
                 "author": (main.get("user") or {}).get("login"), "labels": [label.get("name") if isinstance(label, dict) else str(label) for label in main.get("labels") or []][:20],
                 "body": _clip(str(main.get("body") or ""), L["body"]), "bodyDoc": richtext.from_markdown(str(main.get("body") or ""), github_repo=params["repo"]), "url": gateway.safe_url(main.get("html_url")), "untrustedData": True}
        comments_data = datas[1] if name == "issue" and len(datas) > 1 else datas[3] if name == "pr" and len(datas) > 3 else None
        value["comments"] = [{"author": (item.get("user") or {}).get("login"), "body": _clip(str(item.get("body") or ""), 1000), "doc": richtext.from_markdown(str(item.get("body") or ""), github_repo=params["repo"]), "createdAt": item.get("created_at")} for item in _items(comments_data) if isinstance(item, dict)][-L["comments"]:]
        if name == "pr":
            value.update({"base": (main.get("base") or {}).get("ref"), "head": (main.get("head") or {}).get("ref"), "mergeable": main.get("mergeable"), "mergeableState": main.get("mergeable_state"), "draft": main.get("draft")})
            checks = {"passing": 0, "failing": 0, "pending": 0}
            for run in _items(datas[1] if len(datas) > 1 else None):
                if not isinstance(run, dict): continue
                if run.get("status") != "completed": checks["pending"] += 1
                elif run.get("conclusion") in ("success", "neutral", "skipped"): checks["passing"] += 1
                else: checks["failing"] += 1
            value["checks"] = checks
            value["reviews"] = [{"author": (item.get("user") or {}).get("login"), "state": item.get("state")} for item in _items(datas[2] if len(datas) > 2 else None) if isinstance(item, dict)][-10:]
            if len(datas) > 4: value["extra"], value["extraLanguage"] = _clip(gateway.text_of(values[4]), L["fileChars"]), "diff"
        return value
    if name == "ci":
        runs = [{"name": run.get("name") or run.get("display_title"), "status": run.get("status"), "conclusion": run.get("conclusion"), "branch": run.get("head_branch"), "id": run.get("id"), "url": gateway.safe_url(run.get("html_url"))}
                for run in _items(datas[0] if datas else None) if isinstance(run, dict)][:10]
        return {"kind": "github_item", "itemKind": "ci", "repo": params["repo"], "title": f"CI · {params['repo']}", "runs": runs, "untrustedData": True}
    if name == "job_log":
        text = richtext.strip_ansi(gateway.text_of(values[0]) if values else "")  # terminal colour codes never reach a card
        lines = text.splitlines()
        return {"kind": "github_code", "codeKind": "log", "language": "log", "repo": params["repo"], "title": f"Job {params['jobId']} log", "text": "\n".join(lines[-L["logLines"]:]), "truncated": len(lines) > L["logLines"], "untrustedData": True}
    if name == "file":
        embedded = gateway.resource_of(values[0]) if values else None  # the server sends the file as an embedded resource after a status line
        data = datas[0] if datas and embedded is None else None
        text = embedded if embedded is not None else data.get("content") if isinstance(data, dict) and isinstance(data.get("content"), str) and data.get("encoding") != "base64" else gateway.text_of(values[0]) if values else ""
        if isinstance(data, dict) and data.get("encoding") == "base64":
            import base64
            try: text = base64.b64decode(data["content"]).decode("utf-8")
            except (ValueError, UnicodeDecodeError): text = "[binary file omitted]"
        doc = {"doc": richtext.from_markdown(_clip(text, L["fileChars"]), soft_breaks=False, github_repo=params["repo"])} if richtext.is_markdown(params["path"]) else {}
        return {"kind": "github_code", "codeKind": "file", "repo": params["repo"], "path": params["path"], "ref": params.get("ref"), "title": params["path"], "text": _clip(text, L["fileChars"]), **doc,
                **({"language": richtext.code_language(params["path"])} if richtext.code_language(params["path"]) else {}),
                "truncated": len(text or "") > L["fileChars"] or bool(values and values[0].get("truncated")),
                "url": gateway.safe_url(data.get("html_url")) if isinstance(data, dict) else gateway.safe_url(f"{web_base()}/{params['repo']}/blob/{quote(params.get('ref') or 'HEAD')}/{quote(params['path'].lstrip('/'))}"), "untrustedData": True}
    return None
async def run(uid, body):
    params = understood(body.intent, dict(body.params))
    spec = check(body.intent, params)
    connection_id = params.pop("connectionId", None) or (str(body.connectionId) if body.connectionId else None)
    steps = plan(body.intent, params)
    if isinstance(steps, tuple):
        tool, args, summary = steps
        response = await gateway.invoke(uid, connection_id, tool, args, body.operationId, intent=body.intent, summary=summary)
        response["cardKind"] = spec["card"]
        return response
    actions, values = [], []
    for index, (tool, args) in enumerate(steps):
        operation = body.operationId if index == 0 else f"{body.operationId}:{index}"
        response = await gateway.invoke(uid, connection_id, tool, args, operation, intent=body.intent, summary=f"Read from GitHub ({body.intent}).")
        row = response["action"]; actions.append(row)
        if row["status"] == "failed":
            result = row["result"] or {}
            return {"status": "task", "action": row, "code": result.get("code", "tool_error"), "message": result.get("message", "GitHub returned an error."), "cardKind": spec["card"]}
        values.append(row["result"] if row["status"] == "succeeded" else None)
    shaped = card(body.intent, params, [value for value in values if value is not None])
    if body.intent == "file" and shaped: actions[0] = {**actions[0], "result": None}  # the card already carries the clipped file; don't send it twice
    return {"status": "task", "action": actions[0], "actions": [row["id"] for row in actions], "card": shaped, "cardKind": spec["card"]}
