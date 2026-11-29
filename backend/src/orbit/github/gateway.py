"""GitHub actions (spec §7): reads run at once; writes become digest-bound reviews that run once after Approve on a card.

Its own small engine next to the Google and Notion ones (decision D2, revised): it reuses the generic helpers
(canonical, digest, validate_schema, screening, sealing) and leaves the Google gateway and its table untouched.
"""
import asyncio
import base64
import difflib
import json
import re
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4
from orbit.workspace.gateway import canonical, digest, validate_schema as _validate
from orbit.workspace.config import WorkspaceError
from orbit import confirmations, limiter, richtext
from . import policy, transport
from .config import POLICY, GitHubError, seal, unseal, web_base
from .screening import screen
from .store import action, connection, database, public_action, resolve_connection
PROCESS_ID = str(uuid4())
LIMITS = POLICY["limits"]
_jobs = set()
_repos = {}
KNOWN_FAILURES = ("connection_missing", "connection_changed", "reconnect_required", "sso_required", "installation_required", "rate_limited", "not_configured", "read_only_connection", "content_blocked", "not_found")
def canonical_size(value): return len(canonical(value).encode())
def validate_schema(schema, arguments):
    try: _validate(schema, arguments)
    except WorkspaceError as error:
        if error.detail["code"] == "invalid_arguments":
            raise GitHubError("invalid_arguments", "The arguments don’t match this GitHub tool’s current schema. Use operation=tools with toolName to read the schema, then operation=call.", 422)
        raise GitHubError(error.detail["code"], error.detail["message"], error.status_code)
def safe_url(value):
    """Only https links on github.com (no credentials, default port) survive (spec §8.3, Requirement 8.2)."""
    if not isinstance(value, str) or len(value) > 2000 or any(ord(char) < 33 or char == "\\" for char in value): return None
    try:
        part = urlsplit(value); port = part.port
    except ValueError: return None
    hosts = POLICY["allowedHosts"] + ([urlsplit(web_base()).hostname] if web_base() != POLICY["webBase"] else [])
    if part.scheme != "https" or part.hostname not in hosts or part.username or part.password or port not in (None, 443): return None
    return value
def parse(value):
    if not isinstance(value, dict): return None
    if value.get("structuredContent") not in (None, {}, []): return value["structuredContent"]
    for part in value.get("content", []):
        text = part.get("text") if isinstance(part, dict) and part.get("type") == "text" else None
        if isinstance(text, str):
            try:
                data = json.loads(text)
                if isinstance(data, (dict, list)): return data
            except ValueError: continue
    return None
def text_of(value): return "\n".join(part.get("text", "") for part in (value or {}).get("content", []) if isinstance(part, dict) and part.get("type") == "text")
def resource_of(value):
    """The text of the first embedded resource in a result (a file read), or None."""
    return next((part.get("text", "") for part in (value or {}).get("content", []) if isinstance(part, dict) and part.get("type") == "resource"), None)
def clip(value, limit): return value if not isinstance(value, str) or len(value) <= limit else value[:limit] + f"…and {len(value) - limit} more characters"
# ----- backend-resolved facts for reviews (REST with the user's token; never shown unclipped to the model) -----
async def repo_info(uid, cid, repo):
    if not repo: return None
    key, hit = (uid, repo), _repos.get((uid, repo))
    if hit and time.time() - hit[0] < POLICY["visibilityTtlSeconds"]: return hit[1]
    data = await transport.rest(uid, cid, f"/repos/{quote(repo, safe='/')}")
    info = None if not isinstance(data, dict) else {"fullName": data.get("full_name") or repo, "visibility": data.get("visibility") or ("private" if data.get("private") else "public"),
                                                    "defaultBranch": data.get("default_branch"), "url": safe_url(data.get("html_url")), "archived": bool(data.get("archived"))}
    _repos[key] = (time.time(), info)
    return info
async def target_info(uid, cid, repo, number):
    data = await transport.rest(uid, cid, f"/repos/{quote(repo, safe='/')}/issues/{int(number)}")
    if not isinstance(data, dict): return None
    return {"number": int(number), "title": clip(str(data.get("title") or ""), 300), "state": data.get("state"), "updatedAt": data.get("updated_at"),
            "url": safe_url(data.get("html_url")), "isPullRequest": "pull_request" in data}
async def pull_info(uid, cid, repo, number):
    data = await transport.rest(uid, cid, f"/repos/{quote(repo, safe='/')}/pulls/{int(number)}")
    if not isinstance(data, dict): return None
    sha = (data.get("head") or {}).get("sha")
    checks = {"passing": 0, "failing": 0, "pending": 0}
    if sha:
        runs = await transport.rest(uid, cid, f"/repos/{quote(repo, safe='/')}/commits/{sha}/check-runs?per_page=100") or {}
        for run in runs.get("check_runs", []) if isinstance(runs, dict) else []:
            if run.get("status") != "completed": checks["pending"] += 1
            elif run.get("conclusion") in ("success", "neutral", "skipped"): checks["passing"] += 1
            else: checks["failing"] += 1
    return {"number": int(number), "title": clip(str(data.get("title") or ""), 300), "state": data.get("state"), "merged": bool(data.get("merged")), "draft": bool(data.get("draft")),
            "headSha": sha, "headRef": (data.get("head") or {}).get("ref"), "baseRef": (data.get("base") or {}).get("ref"), "mergeable": data.get("mergeable"),
            "mergeableState": data.get("mergeable_state"), "updatedAt": data.get("updated_at"), "url": safe_url(data.get("html_url")), "checks": checks}
async def file_blob(uid, cid, repo, path, ref):
    data = await transport.rest(uid, cid, f"/repos/{quote(repo, safe='/')}/contents/{quote(path)}" + (f"?ref={quote(ref)}" if ref else ""))
    if not isinstance(data, dict) or data.get("type") != "file": return None, ""
    try: text = base64.b64decode(data.get("content") or "").decode("utf-8")
    except (ValueError, UnicodeDecodeError): text = "[binary file]"
    return data.get("sha"), text
def _diff(path, old, new):
    return list(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile=f"a/{path}", tofile=f"b/{path}", lineterm=""))
def _mentions(text):
    names = set(re.findall(r"(?<![\w@])@([A-Za-z0-9-]+(?:/[A-Za-z0-9_.-]+)?)", text or ""))
    return names
async def resolve(uid, cid, tool, arguments):
    """Everything the review shows and binds: repo visibility, target state, PR head and checks, file diffs, gist visibility."""
    repo_name = policy.repo_of(arguments)
    info, extra, details = {"repo": await repo_info(uid, cid, repo_name) if repo_name else None}, {}, {}
    number = arguments.get("issue_number") or arguments.get("pullNumber")
    if repo_name and isinstance(number, int) and not isinstance(number, bool):
        if tool.name in ("merge_pull_request", "update_pull_request_branch") or (tool.name == "pull_request_review_write"):
            pull = await pull_info(uid, cid, repo_name, number)
            details["pull"] = pull
            if pull:
                extra["head"] = pull["headSha"]  # a merge is bound to the reviewed commit only (spec §7.2)
                if tool.name == "pull_request_review_write": extra["updatedAt"] = pull["updatedAt"]
        else:
            target = await target_info(uid, cid, repo_name, number)
            details["target"] = target
            if target: extra["updatedAt"] = target["updatedAt"]
    if repo_name and tool.name in POLICY["branchTools"] and isinstance(arguments.get("branch"), str):
        branch = arguments["branch"]
        data = await transport.rest(uid, cid, f"/repos/{quote(repo_name, safe='/')}/branches/{quote(branch, safe='')}")
        info["branchProtected"] = bool(isinstance(data, dict) and data.get("protected"))
        files = arguments.get("files") if tool.name == "push_files" else [{"path": arguments.get("path"), "content": "" if tool.name == "delete_file" else arguments.get("content")}]
        lines, blobs, count = [], {}, 0
        for item in (files or [])[:50]:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str): continue
            sha, current = await file_blob(uid, cid, repo_name, item["path"], branch)
            blobs[item["path"]] = sha
            change = _diff(item["path"], current, str(item.get("content") or ""))
            count += sum(1 for line in change if line[:1] in "+-" and not line.startswith(("+++", "---")))
            lines.extend(change)
        extra["blobs"] = blobs
        details["diff"] = "\n".join(lines[:LIMITS["diffLines"]]) + (f"\n…and {len(lines) - LIMITS['diffLines']} more lines" if len(lines) > LIMITS["diffLines"] else "")
        details["fileCount"], details["changedLines"] = len(blobs), count
    if tool.name == "create_gist": info["gistPublic"] = arguments.get("public") is True
    if tool.name == "update_gist" and isinstance(arguments.get("gist_id"), str):
        data = await transport.rest(uid, cid, f"/gists/{quote(arguments['gist_id'], safe='')}")
        info["gistPublic"] = bool(isinstance(data, dict) and data.get("public"))
    return info, extra, details
def summary_of(tool, arguments, repo, extra_summary=None):
    if extra_summary: return extra_summary
    method = arguments.get("method")
    where = f" in {repo}" if repo else ""
    return f"Run GitHub’s {tool.name.replace('_', ' ')}{f' ({method})' if isinstance(method, str) else ''}{where}."
def build_preview(tool, arguments, info, extra, details, tier, warnings, account, summary):
    repo, pull, target = info.get("repo") or {}, details.get("pull"), details.get("target")
    body = arguments.get("body") if isinstance(arguments.get("body"), str) else None
    warnings = list(warnings)
    mentions = _mentions(body)
    if any("/" in name for name in mentions) or len(mentions) > POLICY["warnings"]["mentions"]: warnings.append("This mentions a team or many people, who will be notified.")
    if pull:
        failing, pending = pull["checks"]["failing"], pull["checks"]["pending"]
        if tool.name == "merge_pull_request":
            if failing or pending: warnings.append(f"Checks aren’t all passing: {failing} failing, {pending} pending.")
            if pull["mergeable"] is False or pull["mergeableState"] in ("dirty", "blocked", "behind"): warnings.append(f"GitHub reports this pull request as not ready to merge ({pull['mergeableState'] or 'not mergeable'}).")
        if tool.name == "pull_request_review_write" and str(arguments.get("event", "")).upper() == "APPROVE" and failing: warnings.append("You’re approving a pull request whose checks are failing.")
    if tool.name == "create_pull_request" and arguments.get("base") == repo.get("defaultBranch"): warnings.append("This pull request targets the default branch.")
    if details.get("fileCount", 0) > POLICY["warnings"]["files"] or details.get("changedLines", 0) > POLICY["warnings"]["changedLines"]: warnings.append("This is a large change; read the diff carefully.")
    if tool.name == "actions_run_trigger" and arguments.get("ref") and arguments.get("ref") == repo.get("defaultBranch"): warnings.append("This runs a workflow on the default branch.")
    if tool.name.startswith("update_") and tool.name.endswith("_alert") and str(arguments.get("state", "")).lower() in ("dismissed", "resolved", "closed"): warnings.append("This dismisses a security alert.")
    if tool.name in ("create_repository", "fork_repository") and arguments.get("private") is not True: warnings.append("The new repository will be public.")
    confirmation = None
    if tier == "high": confirmation = repo.get("fullName") or policy.repo_of(arguments) or (f"gist {arguments.get('gist_id')}" if arguments.get("gist_id") else tool.name)
    return {"summary": summary, "account": account, "repo": repo.get("fullName") or policy.repo_of(arguments), "visibility": repo.get("visibility") or "unknown",
            "repoUrl": repo.get("url"), "tier": tier, "warnings": list(dict.fromkeys(warnings)), "confirmationText": confirmation,
            **({"target": target} if target else {}), **({"pull": pull} if pull else {}), **({"diff": details["diff"]} if details.get("diff") else {}),
            **({"body": clip(body, LIMITS["reviewBody"]), "bodyDoc": richtext.from_markdown(clip(body, LIMITS["reviewBody"]), github_repo=policy.repo_of(arguments))} if body else {}), **({"method": arguments["method"]} if isinstance(arguments.get("method"), str) else {})}
async def invoke(uid, connection_id, tool_name, arguments, operation_id, intent=None, summary=None):
    row = resolve_connection(uid, connection_id)
    fingerprint = digest({"connection": row["id"], "tool": tool_name, "arguments": arguments, "intent": intent})
    with database() as db: old = db.execute("SELECT * FROM github_actions WHERE uid=? AND operation_id=?", (uid, str(operation_id))).fetchone()
    if old:
        if old["request_hash"] != fingerprint: raise GitHubError("operation_reused", "This request ID was already used for different arguments.", 409)
        return {"status": "task", "action": reconcile(old)}
    tool = await transport.get_tool(uid, row["id"], tool_name)
    tier = policy.base_tier(tool, arguments)
    if tier == "blocked": raise GitHubError("unsupported_in_orbit", "Orbit doesn’t run this GitHub tool (deleting repositories and administration stay on GitHub).", 403)
    validate_schema(tool.inputSchema, arguments)
    screen(arguments)
    repo = policy.repo_of(arguments)
    binding_extra = {}
    if tier != "read":
        if row["read_only"]: raise GitHubError("read_only_connection", "This GitHub account is connected read-only in Orbit. Change it on the GitHub accounts card to allow changes.", 403)
        info, binding_extra, details = await resolve(uid, row["id"], tool, arguments)
        tier, warnings = policy.resolve(uid, tool, arguments, info)
        preview = build_preview(tool, arguments, info, binding_extra, details, tier, warnings, row["login"], summary_of(tool, arguments, repo, summary))
        # What the assistant asks aloud: a plain yes or no, or (when the repository name must be typed) the name to type.
        preview["approvalPrompt"] = confirmations.prompt("typed", text=preview["confirmationText"]) if tier == "high" and preview.get("confirmationText") else confirmations.prompt("single", summary=confirmations.sentence(preview["summary"]))
        screen(preview)
    else:
        preview = {"summary": summary or "Read from GitHub.", "tier": "read", "repo": repo}
    identifier, now, schema_hash = str(uuid4()), time.time(), digest(tool.inputSchema)
    binding = digest({"provider": "github", "connection": row["id"], "revision": row["revision"], "tool": tool.name, "arguments": arguments, "schema": schema_hash, "tier": tier, "extra": binding_extra})
    payload = {"arguments": arguments, "preview": preview, "_binding": binding_extra}
    with database() as db:
        try:
            db.execute("INSERT INTO github_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?,?,?,?)",
                       (uid, identifier, str(operation_id), fingerprint, row["id"], row["revision"], tool.name, intent, repo, seal(payload), schema_hash, binding, tier,
                        "executing" if tier == "read" else "pending", PROCESS_ID if tier == "read" else None, now, now, now + 600, now if tier == "read" else None))
        except Exception:
            existing = db.execute("SELECT * FROM github_actions WHERE uid=? AND operation_id=?", (uid, str(operation_id))).fetchone()
            if existing and existing["request_hash"] == fingerprint: return {"status": "task", "action": reconcile(existing)}
            raise
    if tier == "read":
        task = launch(uid, identifier)
        try: await asyncio.wait_for(asyncio.shield(task), timeout=18)
        except asyncio.TimeoutError: pass
    return {"status": "task", "action": reconcile(action(uid, identifier))}
def launch(uid, identifier):
    task = asyncio.create_task(run(uid, identifier)); _jobs.add(task); task.add_done_callback(_jobs.discard)
    return task
def reconcile(row):
    now, status = time.time(), row["status"]
    if status == "pending" and row["expires_at"] < now: status = "expired"
    elif status == "executing" and row["process_id"] != PROCESS_ID: status = "unknown"
    if status != row["status"]:
        with database() as db: db.execute("UPDATE github_actions SET status=?,updated_at=? WHERE uid=? AND id=? AND status=?", (status, now, row["uid"], row["id"], row["status"]))
        row = action(row["uid"], row["id"])
    return public_action(row)
async def approve(uid, identifier, binding, typed=None, via="card"):
    confirmations.check_via(via)
    row = action(uid, identifier)
    if row["digest"] != binding: raise GitHubError("review_changed", "This review doesn’t match the saved action.", 409)
    if row["status"] != "pending" or row["expires_at"] < time.time(): return {"status": "task", "action": reconcile(row)}
    account = connection(uid, row["connection_id"])
    if account["revision"] != row["connection_revision"]: raise GitHubError("connection_changed", "The GitHub account connection changed. Prepare a new review.", 409)
    payload = unseal(row["payload"])
    if row["tier"] == "high":
        expected = (payload["preview"].get("confirmationText") or "").strip()
        if not expected or (typed or "").strip() != expected:
            raise GitHubError("typed_confirmation_required", f"Type “{expected}” exactly on the card to approve this.", 409)
    tool = await transport.get_tool(uid, account["id"], row["tool"], fresh=True)  # the approval-time schema check never trusts the cache
    if digest(tool.inputSchema) != row["schema_hash"]: transport.invalidate(uid, account["id"]); raise GitHubError("tool_changed", "GitHub changed this tool’s fields. Prepare a new review.", 409)
    _repos.pop((uid, row["repo"]), None)
    info, current, _ = await resolve(uid, account["id"], tool, payload["arguments"])
    if current != payload.get("_binding", {}):
        what = "A new commit was pushed to this pull request" if current.get("head") != payload["_binding"].get("head") else "This changed on GitHub"
        raise GitHubError("review_changed", f"{what} after the review was prepared. Nothing ran. Prepare a new review.", 409)
    # The private-to-public guard again at approval time: a private read that ran in parallel with preparing this change may
    # have been recorded after the review was built (spec: parallel-tools §5). A higher tier now means a new review.
    tier, _ = policy.resolve(uid, tool, payload["arguments"], info)
    if policy.ORDER[tier] > policy.ORDER[row["tier"]]:
        raise GitHubError("review_changed", "Orbit read private content after this review was prepared, so this change now needs a typed confirmation. Nothing ran. Prepare a new review.", 409)
    with database() as db:
        changed = db.execute("UPDATE github_actions SET status='executing',process_id=?,started_at=?,updated_at=?,payload=? WHERE uid=? AND id=? AND status='pending' AND expires_at>?",
                             (PROCESS_ID, time.time(), time.time(), seal({**payload, "approvedVia": via}), uid, identifier, time.time())).rowcount
    if changed: launch(uid, identifier)  # only the approval that wins this update runs the action, even when several devices approve together
    return {"status": "task", "action": reconcile(action(uid, identifier))}
def cancel(uid, identifier, via="card"):
    confirmations.check_via(via)
    row = action(uid, identifier)
    if row["status"] != "pending": raise GitHubError("already_started", "This task has already started. Check its result before trying again.", 409)
    with database() as db: db.execute("UPDATE github_actions SET status='cancelled',updated_at=?,payload=? WHERE uid=? AND id=? AND status='pending'", (time.time(), seal({**unseal(row["payload"]), "decidedVia": via}), uid, identifier))
    return {"status": "task", "action": public_action(action(uid, identifier))}
async def _note_privacy(uid, cid, row, value):
    """Records that a read returned private content (repo, visibility, time; never the content) for the guard (spec §8.2)."""
    repo = row["repo"]
    if repo:
        info = await repo_info(uid, cid, repo)
        if info and info["visibility"] in ("private", "internal"): policy.note_private_read(uid, repo, info["visibility"])
        return
    raw = json.dumps(value, ensure_ascii=False)
    if re.search(r'"private":\s*true|"visibility":\s*"(?:private|internal)"|"public":\s*false', raw): policy.note_private_read(uid, None, "private")
async def run(uid, identifier):
    row = action(uid, identifier)
    read = row["tier"] == "read"
    try:
        account = connection(uid, row["connection_id"])
        if account["revision"] != row["connection_revision"]: raise GitHubError("connection_changed", "The GitHub account changed before this ran.", 409)
        payload = unseal(row["payload"])
        arguments = dict(payload["arguments"])
        if row["tool"] == "merge_pull_request" and payload.get("_binding", {}).get("head"):
            arguments["expectedHeadSha"] = payload["_binding"]["head"]  # GitHub itself refuses the merge if the head moved after approval
        async def attempt():
            value = transport.public_result(await asyncio.wait_for(transport.call(uid, row["connection_id"], row["tool"], arguments), timeout=120), tail=row["tool"] == "get_job_logs")
            failure = transport.tool_error(value)
            if read and failure and failure[0] == "rate_limited": raise limiter.rate_limited(GitHubError, failure[1])
            return value
        if read: value = await limiter.read_with_retry("github", attempt)  # one bounded retry for reads only
        else:
            async with limiter.approved("github", uid, row["connection_id"]): value = await attempt()  # approved changes run one at a time, never retried
        failure = transport.tool_error(value)
        if failure: status, value = "failed", {**value, "code": failure[0], "message": failure[1]}
        else:
            status = "succeeded"
            if read: await _note_privacy(uid, row["connection_id"], row, value)
    except asyncio.CancelledError:
        status, value = "unknown", {"message": "The server stopped while this task was in flight. Check GitHub before retrying."}
    except Exception as error:
        known = isinstance(error, GitHubError) and error.detail["code"] in KNOWN_FAILURES
        status = "failed" if read or known else "unknown"
        value = {"code": error.detail["code"], "message": error.detail["message"]} if isinstance(error, GitHubError) else {"message": "No GitHub result was confirmed. Check GitHub before retrying this task."}
    with database() as db:
        db.execute("UPDATE github_actions SET status=?,result=?,updated_at=? WHERE uid=? AND id=? AND process_id=?", (status, seal(value), time.time(), uid, identifier, PROCESS_ID))
def _iso(seconds): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))
async def check(uid, identifier):
    """Check GitHub (spec §7.3): an `unknown` curated write becomes succeeded (reconciled) only on exactly one matching result."""
    row = action(uid, identifier)
    if row["status"] != "unknown": return {"status": "task", "action": reconcile(row)}
    payload, started = unseal(row["payload"]), (row["started_at"] or row["created_at"]) - 5
    arguments, cid, repo = payload["arguments"], row["connection_id"], row["repo"]
    login = connection(uid, cid)["login"]
    path, matches = f"/repos/{quote(repo or '', safe='/')}", []
    if row["tool"] == "issue_write" and arguments.get("method") == "create" and repo:
        items = await transport.rest(uid, cid, f"{path}/issues?creator={quote(login)}&state=all&since={_iso(started)}&per_page=50") or []
        matches = [item for item in items if isinstance(item, dict) and item.get("title") == arguments.get("title") and "pull_request" not in item and (item.get("created_at") or "") >= _iso(started)]
    elif row["tool"] == "add_issue_comment" and repo:
        items = await transport.rest(uid, cid, f"{path}/issues/{int(arguments['issue_number'])}/comments?since={_iso(started)}&per_page=100") or []
        matches = [item for item in items if isinstance(item, dict) and (item.get("user") or {}).get("login") == login and item.get("body") == arguments.get("body")]
    elif row["tool"] == "merge_pull_request" and repo:
        pull = await transport.rest(uid, cid, f"{path}/pulls/{int(arguments['pullNumber'])}") or {}
        matches = [pull] if pull.get("merged") and (pull.get("merged_at") or "") >= _iso(started) else []
    elif row["tool"] == "create_pull_request" and repo:
        items = await transport.rest(uid, cid, f"{path}/pulls?state=open&head={quote(str(arguments.get('owner')) + ':' + str(arguments.get('head')))}&base={quote(str(arguments.get('base')))}") or []
        matches = [item for item in items if isinstance(item, dict) and (item.get("created_at") or "") >= _iso(started)]
    else:
        return {"status": "task", "action": public_action(row), "message": "Orbit can’t check this kind of change automatically. Open GitHub to see whether it happened."}
    if len(matches) == 1:
        result = {"reconciled": True, "message": "Found the change on GitHub.", "url": safe_url(matches[0].get("html_url"))}
        with database() as db:
            db.execute("UPDATE github_actions SET status='succeeded',result=?,updated_at=? WHERE uid=? AND id=? AND status='unknown'", (seal(result), time.time(), uid, identifier))
        return {"status": "task", "action": public_action(action(uid, identifier))}
    return {"status": "task", "action": public_action(action(uid, identifier)), "message": "Orbit couldn’t confirm the change. Open GitHub to check before trying again."}
async def shutdown():
    jobs = list(_jobs)
    for task in jobs: task.cancel()
    if jobs: await asyncio.gather(*jobs, return_exceptions=True)
