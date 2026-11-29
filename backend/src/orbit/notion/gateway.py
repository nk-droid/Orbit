"""Notion actions (spec §7): reads run at once; writes become digest-bound reviews that run once after Approve on a card.

Built as its own small engine next to orbit.workspace.gateway (decision D1, revised): it reuses the generic helpers
(canonical, digest, validate_schema, screening, sealing) and keeps Google's code and tables untouched.
"""
import asyncio
import json
import time
from urllib.parse import urlsplit
from uuid import uuid4
from orbit.workspace.gateway import canonical, digest, validate_schema as _validate
from orbit.workspace.config import WorkspaceError
from orbit import limiter, richtext
from . import policy, transport
from .config import POLICY, NotionError, seal, unseal
from .screening import screen
from .store import action, connection, database, public_action, resolve_connection
PROCESS_ID = str(uuid4())
_jobs = set()
NOT_AN_ID = "Orbit can’t open “{target}” in Notion. Use a page ID or link from a result, not a title: find the page with intent=search, then call the tool again now with its id."
KNOWN_FAILURES = ("connection_missing", "connection_changed", "reconnect_required", "no_access", "rate_limited", "plan_required", "not_configured", "read_only_connection", "content_blocked")
def validate_schema(schema, arguments):
    try: _validate(schema, arguments)
    except WorkspaceError as error:
        if error.detail["code"] == "invalid_arguments":
            raise NotionError("invalid_arguments", "The arguments don’t match this Notion tool’s current schema. Use operation=tools with toolName to read the schema, then operation=call.", 422)
        raise NotionError(error.detail["code"], error.detail["message"], error.status_code)
def parse(value):
    """The first JSON object in a tool result (structured content first, then text parts), or None."""
    if not isinstance(value, dict): return None
    if isinstance(value.get("structuredContent"), dict) and value["structuredContent"]: return value["structuredContent"]
    for part in value.get("content", []):
        text = part.get("text") if isinstance(part, dict) else None
        if isinstance(text, str):
            try:
                data = json.loads(text)
                if isinstance(data, dict): return data
            except ValueError: continue
    return None
def text_of(value):
    return "\n".join(part.get("text", "") for part in (value or {}).get("content", []) if isinstance(part, dict) and part.get("type") == "text")
def safe_url(value):
    """Only https links on Notion's own hosts (no credentials, default port) survive; anything else is dropped (spec §8.3)."""
    if not isinstance(value, str) or len(value) > 2000: return None
    try: part = urlsplit(value)
    except ValueError: return None
    try: port = part.port
    except ValueError: return None
    if part.scheme != "https" or part.hostname not in POLICY["allowedHosts"] or part.username or part.password or port not in (None, 443): return None
    if any(ord(char) < 33 or char in "\\" for char in value): return None
    return value
def page_info(data, fallback_id=None):
    """Title, URL, path, last-edited time and location hints from a fetched page or database (best effort across shapes)."""
    if not isinstance(data, dict): return None
    title = data.get("title") or (data.get("properties") or {}).get("title") or data.get("name")
    if isinstance(title, list): title = "".join(str(part.get("plain_text", "")) if isinstance(part, dict) else str(part) for part in title)
    path = data.get("path")
    if isinstance(path, list): path = [str(item.get("title", item)) if isinstance(item, dict) else str(item) for item in path]
    edited = data.get("page_last_edited_at") or data.get("last_edited_time") or data.get("lastEdited") or data.get("last_edited_at") or data.get("timestamp")  # `timestamp`: search results
    return {"id": str(data.get("id") or fallback_id or "")[:300], "title": str(title or "Untitled")[:200], "url": safe_url(data.get("url")),
            "path": path if isinstance(path, (list, str)) else None, "lastEdited": str(edited) if edited else None,
            "teamspace": data.get("teamspace") or data.get("teamspace_id"), "shared": data.get("shared"), "public": data.get("public") or data.get("published"),
            "inTrash": bool(data.get("in_trash") or data.get("archived"))}
async def fetch_info(uid, connection_id, target):
    try:
        value = transport.public_result(await transport.call(uid, connection_id, "notion-fetch", {"id": target}))
    except NotionError as error:
        if error.detail["code"] == "reconnect_required": raise
        return None
    if value.get("isError"): return None
    data = parse(value)
    if data is None and text_of(value): data = {"id": target, "title": text_of(value).strip().splitlines()[0].lstrip("# ")[:200]}
    return page_info(data, target)
def _clip(value, limit):
    if isinstance(value, str): return value if len(value) <= limit else value[:limit] + f"…and {len(value) - limit} more characters"
    return value
def build_preview(tool, arguments, infos, tier, warnings, extra=None):
    found = [infos.get(target) or {"id": target, "title": None, "path": None} for target in policy.targets(arguments)][:10]
    for item in found: item["location"] = policy.location(item if item.get("title") is not None else None)
    body = None
    for key in ("content", "markdown", "text", "new_text"):
        if isinstance(arguments.get(key), str): body = arguments[key]; break
    pages = arguments.get("pages")
    if body is None and isinstance(pages, list) and pages and isinstance(pages[0], dict) and isinstance(pages[0].get("content"), str): body = pages[0]["content"]
    properties = arguments.get("properties") if isinstance(arguments.get("properties"), dict) else None
    titles = [item["title"] for item in found if item.get("title")]
    affected = policy.count(arguments)
    summary = (extra or {}).get("summary") or f"Run Notion’s {tool.name.removeprefix('notion-').replace('-', ' ')} tool."
    named = f" ({', '.join(f'“{title}”' for title in titles[:3])}{' and more' if len(titles) > 3 else ''})" if titles else ""
    # What the assistant asks aloud; the user's own yes or no (spoken or typed) is matched on their device (spec §7.5).
    prompt = f"{summary.rstrip('.')}{named}.{' Note: ' + warnings[0].rstrip('.') + '.' if warnings else ''} Should I go ahead? Say yes or no."
    preview = {"summary": summary, "approvalPrompt": prompt,
               "targets": found, "count": affected, "tier": tier, "warnings": warnings,
               **({"body": _clip(body, POLICY["limits"]["reviewBody"]), "bodyDoc": richtext.from_notion(_clip(body, POLICY["limits"]["reviewBody"]))} if body else {}), **({"properties": properties} if properties else {}),
               **({"attendees": policy.attendees(arguments)} if tool.name in POLICY["calendarAttendeeTools"] else {})}
    if extra: preview.update({key: value for key, value in extra.items() if key != "summary"})
    return preview
def _binding_extra(infos):
    return {target: (info or {}).get("lastEdited") for target, info in sorted(infos.items())}
async def invoke(uid, connection_id, tool_name, arguments, operation_id, intent=None, extra=None):
    row = resolve_connection(uid, connection_id)
    if any(key in arguments for key in POLICY["backendOnlyArguments"]):
        raise NotionError("backend_only_argument", "Confirmation fields are set by Orbit after the user approves on the card. Leave them out.", 422)
    fingerprint = digest({"connection": row["id"], "tool": tool_name, "arguments": arguments, "intent": intent})
    with database() as db: old = db.execute("SELECT * FROM notion_actions WHERE uid=? AND operation_id=?", (uid, str(operation_id))).fetchone()
    if old:
        if old["request_hash"] != fingerprint: raise NotionError("operation_reused", "This request ID was already used for different arguments.", 409)
        return {"status": "task", "action": reconcile(old)}
    tool = await transport.get_tool(uid, row["id"], tool_name)
    tier = policy.base_tier(tool)
    if tier == "blocked": raise NotionError("unsupported_in_orbit", "Orbit doesn’t run this Notion tool (file uploads, Custom Agent sessions and Skill changes stay in Notion).", 403)
    validate_schema(tool.inputSchema, {**arguments, **POLICY["confirmedOnApproval"].get(tool.name, {})})
    screen(arguments)
    infos = {}
    if tier != "read":
        if row["read_only"]: raise NotionError("read_only_connection", "This Notion workspace is connected read-only in Orbit. Change it on the Notion workspaces card to allow changes.", 403)
        for target in policy.targets(arguments)[:10]: infos[target] = await fetch_info(uid, row["id"], target)
        # A review must name a page Orbit has opened: the model sometimes sends a page's title where its ID belongs.
        missing = [target for target, info in infos.items() if info is None] if intent else []
        if missing: raise NotionError("invalid_params", NOT_AN_ID.format(target=missing[0][:120]), 422)
        tier, warnings = policy.resolve(uid, tool, arguments, infos)
        preview = build_preview(tool, arguments, infos, tier, warnings, extra)
        screen(preview)
    else:
        preview = {"summary": (extra or {}).get("summary") or "Read from Notion.", "tier": "read"}
    identifier, now, schema_hash = str(uuid4()), time.time(), digest(tool.inputSchema)
    binding = digest({"provider": "notion", "connection": row["id"], "revision": row["revision"], "tool": tool.name, "arguments": arguments, "schema": schema_hash, "tier": tier, "extra": _binding_extra(infos)})
    payload = {"arguments": arguments, "preview": preview, "_binding": _binding_extra(infos)}
    with database() as db:
        try:
            db.execute("INSERT INTO notion_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?,?,?,?,?)",
                       (uid, identifier, str(operation_id), fingerprint, row["id"], row["revision"], tool.name, intent, seal(payload), schema_hash, binding, tier,
                        "executing" if tier == "read" else "pending", PROCESS_ID if tier == "read" else None, now, now, now + 600, now if tier == "read" else None))
        except Exception:
            existing = db.execute("SELECT * FROM notion_actions WHERE uid=? AND operation_id=?", (uid, str(operation_id))).fetchone()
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
        with database() as db: db.execute("UPDATE notion_actions SET status=?,updated_at=? WHERE uid=? AND id=? AND status=?", (status, now, row["uid"], row["id"], row["status"]))
        row = action(row["uid"], row["id"])
    return public_action(row)
APPROVAL_SOURCES = ("card", "voice", "typed")
async def approve(uid, identifier, binding, via="card"):
    row = action(uid, identifier)
    if row["digest"] != binding: raise NotionError("review_changed", "This review doesn’t match the saved action.", 409)
    if row["status"] != "pending" or row["expires_at"] < time.time(): return {"status": "task", "action": reconcile(row)}
    account = connection(uid, row["connection_id"])
    if account["revision"] != row["connection_revision"]: raise NotionError("connection_changed", "The Notion workspace connection changed. Prepare a new review.", 409)
    payload = unseal(row["payload"])
    if via not in APPROVAL_SOURCES: raise NotionError("invalid_approval", "Approve on the card, or answer yes or no to Orbit's question.", 422)
    tool = await transport.get_tool(uid, account["id"], row["tool"], fresh=True)  # the approval-time schema check never trusts the cache
    if digest(tool.inputSchema) != row["schema_hash"]: transport.invalidate(uid, account["id"]); raise NotionError("tool_changed", "Notion changed this tool’s fields. Prepare a new review.", 409)
    infos = {}
    for target, edited in payload.get("_binding", {}).items():
        info = infos[target] = await fetch_info(uid, account["id"], target)
        if (info or {}).get("lastEdited") != edited:
            raise NotionError("review_changed", "This page changed in Notion after the review was prepared. Nothing ran. Prepare a new review.", 409)
    # The shared-location guard again at approval time: a private page read in parallel with preparing this change may have
    # been recorded after the review was built (spec: parallel-tools §5). A higher tier now means a new review.
    tier, _ = policy.resolve(uid, tool, payload["arguments"], infos)
    if policy.ORDER[tier] > policy.ORDER[row["tier"]]:
        raise NotionError("review_changed", "Orbit read a private page after this review was prepared, so this change now needs a closer review. Nothing ran. Prepare a new review.", 409)
    with database() as db:
        changed = db.execute("UPDATE notion_actions SET status='executing',process_id=?,started_at=?,updated_at=?,payload=? WHERE uid=? AND id=? AND status='pending' AND expires_at>?",
                             (PROCESS_ID, time.time(), time.time(), seal({**payload, "approvedVia": via}), uid, identifier, time.time())).rowcount
    if changed: launch(uid, identifier)  # only the approval that won the update runs the action, even when several devices approve together
    return {"status": "task", "action": reconcile(action(uid, identifier))}
def cancel(uid, identifier, via="card"):
    if via not in APPROVAL_SOURCES: raise NotionError("invalid_approval", "Reject on the card, or answer yes or no to Orbit's question.", 422)
    row = action(uid, identifier)
    if row["status"] != "pending": raise NotionError("already_started", "This task has already started. Check its result before trying again.", 409)
    with database() as db: db.execute("UPDATE notion_actions SET status='cancelled',updated_at=?,payload=? WHERE uid=? AND id=? AND status='pending'", (time.time(), seal({**unseal(row["payload"]), "decidedVia": via}), uid, identifier))
    return {"status": "task", "action": public_action(action(uid, identifier))}
def _note_privacy(uid, tool, value):
    if tool == "notion-list-private-pages": policy.note_private_read(uid); return
    if tool == "notion-fetch" and policy.location(page_info(parse(value))) == "private": policy.note_private_read(uid)
def _finished(tool, payload, value):
    """A sentence and a link for the card and the assistant, instead of Notion's raw answer."""
    pages = (parse(value) or {}).get("pages")
    made = safe_url((pages[0] or {}).get("url")) if isinstance(pages, list) and pages and isinstance(pages[0], dict) else None
    targets = (payload.get("preview") or {}).get("targets") or []
    url = made or next((item["url"] for item in targets if isinstance(item, dict) and item.get("url")), None)
    return {"message": "Created in Notion." if tool == "notion-create-pages" else "Moved to Notion’s Trash." if tool == "notion-delete-pages" else "Done in Notion.", **({"url": url} if url else {})}
async def run(uid, identifier):
    row = action(uid, identifier)
    read = row["tier"] == "read"
    try:
        account = connection(uid, row["connection_id"])
        if account["revision"] != row["connection_revision"]: raise NotionError("connection_changed", "The Notion workspace changed before this ran.", 409)
        arguments = {**unseal(row["payload"])["arguments"], **POLICY["confirmedOnApproval"].get(row["tool"], {})}
        async def attempt():
            value = transport.public_result(await asyncio.wait_for(transport.call(uid, row["connection_id"], row["tool"], arguments), timeout=120))
            failure = transport.tool_error(value)
            if read and failure and failure[0] == "rate_limited": raise limiter.rate_limited(NotionError, failure[1], transport.tool_wait(value))
            return value
        if read: value = await limiter.read_with_retry("notion", attempt)  # one bounded retry for reads only
        else:
            async with limiter.approved("notion", uid, row["connection_id"]): value = await attempt()  # approved changes are never retried
        failure = transport.tool_error(value)
        if failure: status, value = "failed", {**value, "code": failure[0], "message": failure[1]}
        else:
            status = "succeeded"
            if read: _note_privacy(uid, row["tool"], value)
            else: value = {**value, **_finished(row["tool"], unseal(row["payload"]), value)}
    except asyncio.CancelledError:
        status, value = "unknown", {"message": "The server stopped while this task was in flight. Check Notion before retrying."}
    except Exception as error:
        known = isinstance(error, NotionError) and error.detail["code"] in KNOWN_FAILURES
        status = "failed" if read or known else "unknown"
        value = {"code": error.detail["code"], "message": error.detail["message"]} if isinstance(error, NotionError) else {"message": "No Notion result was confirmed. Check Notion before retrying this task."}
    with database() as db:
        db.execute("UPDATE notion_actions SET status=?,result=?,updated_at=? WHERE uid=? AND id=? AND process_id=?", (status, seal(value), time.time(), uid, identifier, PROCESS_ID))
async def check(uid, identifier):
    """Check Notion (spec §7.3): an `unknown` curated write becomes succeeded (reconciled) only on exactly one matching change."""
    row = action(uid, identifier)
    if row["status"] != "unknown": return {"status": "task", "action": reconcile(row)}
    payload, started = unseal(row["payload"]), row["started_at"] or row["created_at"]
    arguments, cid, matches = payload["arguments"], row["connection_id"], []
    if row["intent"] in ("update_properties", "comment", "trash"):
        for target in policy.targets(arguments)[:10]:
            if row["intent"] == "comment":
                value = transport.public_result(await transport.call(uid, cid, "notion-get-comments", {"page_id": target}))
                text = arguments.get("markdown") or arguments.get("text") or ""
                if text and text in text_of(value): matches.append(target)
            else:
                info = await fetch_info(uid, cid, target)
                if row["intent"] == "trash" and (info is None or info.get("inTrash")): matches.append(target)
                if row["intent"] == "update_properties" and info and info.get("lastEdited") and info["lastEdited"] > time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(started)): matches.append(target)
        ok = len(matches) == len(policy.targets(arguments)[:10]) and bool(matches)
    elif row["intent"] == "create_page":
        title = ((arguments.get("pages") or [{}])[0].get("properties") or {}).get("title")
        value = transport.public_result(await transport.call(uid, cid, "notion-search", {"query": title or ""}))
        data = parse(value) or {}
        items = [item for item in (data.get("results") or data.get("pages") or []) if isinstance(item, dict) and item.get("title") == title]
        ok = len(items) == 1
        matches = [items[0].get("url")] if ok else []
    else:
        return {"status": "task", "action": public_action(row), "message": "Orbit can’t check this kind of change automatically. Open Notion to see whether it happened."}
    if ok:
        result = {"reconciled": True, "message": "Found the change in Notion.", "matches": matches[:10]}
        with database() as db:
            db.execute("UPDATE notion_actions SET status='succeeded',result=?,updated_at=? WHERE uid=? AND id=? AND status='unknown'", (seal(result), time.time(), uid, identifier))
    return {"status": "task", "action": public_action(action(uid, identifier)), **({} if ok else {"message": "Orbit couldn’t confirm the change. Open Notion to check before trying again."})}
async def shutdown():
    jobs = list(_jobs)
    for task in jobs: task.cancel()
    if jobs: await asyncio.gather(*jobs, return_exceptions=True)
def canonical_size(value): return len(canonical(value).encode())
