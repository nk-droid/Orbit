"""Curated Notion intents (spec §5.4): simple parameters → one Notion tool, plus card shaping for reads."""
import asyncio
import re
from uuid import uuid5
from urllib.parse import urlsplit
from orbit import richtext
from orbit.limiter import CONFIG as PARALLEL
from .config import INTENTS, POLICY, NotionError
from . import gateway
LIMITS = POLICY["limits"]
BATCH_CHARS = PARALLEL["batchChars"]["notion"]
def page_id(url):
    """The page ID in a notion.so link (the last 32 hex characters of the path), as a dashed UUID, or None."""
    if not isinstance(url, str): return None
    try: path = urlsplit(url).path
    except ValueError: return None
    found = re.findall(r"[0-9a-fA-F]{32}", path.replace("-", ""))
    if not found: return None
    raw = found[-1].lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
def _check(name, params):
    spec = INTENTS["intents"].get(name)
    if spec is None: raise NotionError("unknown_intent", "Unknown Notion intent. Use one of: " + ", ".join(INTENTS["intents"]), 422)
    allowed = set(spec["params"]) | {"connectionId"}
    extra = sorted(set(params) - allowed)
    if extra: raise NotionError("invalid_params", f"Unsupported fields for {name}: {', '.join(extra)}.", 422)
    for key, rule in spec["params"].items():
        value = params.get(key)
        if value is None:
            if rule.get("required"): raise NotionError("invalid_params", f"{name} needs {key}.", 422)
            continue
        if "enum" in rule and value not in rule["enum"]: raise NotionError("invalid_params", f"{key} must be one of {', '.join(rule['enum'])}.", 422)
        kind = rule.get("type")
        if kind == "string" and (not isinstance(value, str) or not value.strip() or len(value) > rule.get("max", 300)): raise NotionError("invalid_params", f"{key} must be text of at most {rule.get('max', 300)} characters.", 422)
        if kind == "array" and (not isinstance(value, list) or not value or len(value) > rule.get("max", 10) or not all(isinstance(item, str) and 0 < len(item) <= 300 for item in value)):
            raise NotionError("invalid_params", f"{key} must be a list of 1 to {rule.get('max', 10)} page IDs or URLs.", 422)
        if kind == "object" and (not isinstance(value, dict) or not value or len(value) > 30): raise NotionError("invalid_params", f"{key} must be an object with 1 to 30 properties.", 422)
    return spec
def build(name, params):
    """The tool, its arguments and the review summary for an intent."""
    p = params
    if name == "search":
        if p.get("scope") == "connected": return "notion-connector-search", {"question": p["query"]}, f"Search connected sources for “{p['query']}”."
        return "notion-search", {"query": p["query"]}, f"Search Notion for “{p['query']}”."
    if name == "recent": return "notion-list-recent-pages", {"limit": LIMITS["listItems"]}, "List recently viewed Notion pages."
    if name == "page": return "notion-fetch", {"id": p["pageId"]}, "Read a Notion page."
    if name == "comments": return "notion-get-comments", {"page_id": p["pageId"]}, "Read the comments on a Notion page."
    if name == "query_database": return "notion-query-data-sources", {"mode": "rows", "data_source_url": p["dataSourceUrl"], "limit": LIMITS["rows"]}, "Read rows from a Notion database."
    if name == "create_page":
        page = {"properties": {"title": p["title"]}, **({"content": p["markdown"]} if p.get("markdown") else {})}
        args = {"pages": [page], **({"parent": {"page_id": p["parentId"]}} if p.get("parentId") else {"creation_mode": "draft"})}
        return "notion-create-pages", args, f"Create a page called “{p['title']}”" + (" under the chosen parent." if p.get("parentId") else " in your private pages.")
    if name == "update_properties":
        return "notion-update-page", {"page_id": p["pageId"], "command": "update_properties", "properties": p["properties"]}, "Change properties on a Notion page."
    if name == "comment": return "notion-create-comment", {"page_id": p["pageId"], "markdown": p["text"]}, "Add a comment to a Notion page."
    if name == "trash":
        count = len(p["pageIds"])
        return "notion-delete-pages", {"page_ids": p["pageIds"]}, f"Move {count} page{'s' if count != 1 else ''} to Notion’s Trash (restorable from Trash)."
    raise NotionError("unknown_intent", "Unknown Notion intent.", 422)
def _items(data):
    for key in ("results", "pages", "items", "backlinks", "comments", "discussions", "rows"):
        if isinstance((data or {}).get(key), list): return data[key]
    return []
def _clip(value, limit): return value if not isinstance(value, str) or len(value) <= limit else value[:limit] + "…"
def card(name, result):
    """Card data for a read intent, clipped per kind. Content stays untrusted."""
    value = result or {}
    data = gateway.parse(value)
    if name in ("search", "recent", "query_database"):
        rows = []
        limit = LIMITS["rows"] if name == "query_database" else LIMITS["listItems"]
        for item in _items(data)[:limit]:
            if not isinstance(item, dict): continue
            if name == "query_database":
                rows.append({"title": _clip(str(item.get("title") or item.get("Name") or item.get("name") or "Row"), 200), "url": gateway.safe_url(item.get("url")),
                             "properties": {str(key)[:80]: _clip(item_value if isinstance(item_value, str) else str(item_value), LIMITS["propertyValue"]) for key, item_value in list(item.items())[:12] if key not in ("url", "id")}})
            else:
                info = gateway.page_info(item) or {}
                # Notion's lists often carry only a URL; the model needs an ID it can pass to page or pages (spec: parallel-tools §4.4).
                rows.append({"id": info.get("id") or page_id(item.get("url")) or "", "title": info.get("title"), "url": info.get("url"), "type": item.get("type"), "path": info.get("path"), "lastEdited": info.get("lastEdited")})
        text = "" if rows else _clip(gateway.text_of(value), 4000)
        return {"kind": "notion_list", "intent": name, "items": rows, **({"text": text} if text else {}), "untrustedData": True}
    if name == "page":
        info = gateway.page_info(data) or {}
        body = (data or {}).get("text") or (data or {}).get("content") or (data or {}).get("markdown") or gateway.text_of(value)
        source = body if isinstance(body, str) else str(body)
        return {"kind": "notion_page", "title": info.get("title") or "Notion page", "url": info.get("url"), "path": info.get("path"), "lastEdited": info.get("lastEdited"),
                "markdown": _clip(source, LIMITS["pageMarkdown"]), "doc": richtext.from_notion(source, info.get("title"), info.get("url")), "untrustedData": True}
    if name == "comments":
        comments = []
        for item in _items(data)[-LIMITS["comments"]:]:
            if isinstance(item, dict): comments.append({"author": str(item.get("author") or item.get("created_by") or "")[:80], "text": _clip(str(item.get("text") or item.get("markdown") or item.get("content") or ""), 1000), "byYou": bool(item.get("by_you") or item.get("byYou"))})
        return {"kind": "notion_page", "title": "Comments", "comments": comments, **({} if comments else {"markdown": _clip(gateway.text_of(value), 4000)}), "untrustedData": True}
    return None
async def pages(uid, body, params, connection_id):
    """intent=pages: one ordinary page read per ID, run in parallel within the per-connection cap. Each read is its own action
    (audit, 24-hour purge, shared-location guard); one failing page doesn't hide the others."""
    targets = list(dict.fromkeys(params["pageIds"]))
    from .store import resolve_connection
    connection_id = resolve_connection(uid, connection_id)["id"]  # connection problems fail the whole request once, before any Notion call
    async def one(index, target):
        try:
            response = await gateway.invoke(uid, connection_id, "notion-fetch", {"id": target}, uuid5(body.operationId, f"pages:{index}:{target}"), intent="page", extra={"summary": "Read a Notion page."})
        except NotionError as error: return None, {"id": target, "status": "failed", "code": error.detail["code"], "message": error.detail["message"]}
        row = response["action"]
        if row["status"] == "succeeded":
            shaped = card("page", row["result"]) or {}
            markdown = shaped.get("markdown") or ""
            return row["id"], {"id": target, "status": "succeeded", "title": shaped.get("title"), "url": shaped.get("url"), "path": shaped.get("path"), "lastEdited": shaped.get("lastEdited"),
                               "markdown": _clip(markdown, BATCH_CHARS), **({"doc": shaped["doc"]} if shaped.get("doc") else {}), **({"truncated": True} if len(markdown) > BATCH_CHARS else {})}
        result = row["result"] if isinstance(row["result"], dict) else {}
        return row["id"], {"id": target, "status": row["status"] if row["status"] != "succeeded" else "failed", "taskId": row["id"], **({"code": result["code"], "message": result.get("message")} if result.get("code") else {})}
    done = await asyncio.gather(*(one(index, target) for index, target in enumerate(targets)))
    items = [item for _, item in done]
    ok = sum(1 for item in items if item["status"] == "succeeded")
    return {"status": "task", "actions": [identifier for identifier, _ in done if identifier], "cardKind": "notion_pages",
            "card": {"kind": "notion_pages", "items": items, "untrustedData": True},
            "message": f"Read {ok} of {len(items)} pages." + ("" if ok == len(items) else " Pages that failed carry their code; still-running ones a taskId to check.")}
ALL = INTENTS["allPages"]
SECTION_TOOLS = (("private", "notion-list-private-pages"), ("shared", "notion-list-shared-pages"), ("favorites", "notion-list-favorite-pages"))
async def all_pages(uid, body, connection_id):
    """intent=all_pages: browse instead of search (no query needed). The Private, Shared and Favorites sidebar sections, every
    joined teamspace and the pages the user created are read in parallel (each call is an ordinary read action within the
    per-connection cap), then merged without duplicates, up to allPages.max. Sections that fail carry their code."""
    from .store import resolve_connection
    connection_id = resolve_connection(uid, connection_id)["id"]
    async def read(tool, arguments, tag):
        try: response = await gateway.invoke(uid, connection_id, tool, arguments, uuid5(body.operationId, f"all:{tag}"), intent="all_pages", extra={"summary": "List Notion pages."})
        except NotionError as error: return None, error.detail["code"]
        row = response["action"]
        if row["status"] != "succeeded": return None, (row["result"] or {}).get("code") if isinstance(row["result"], dict) else row["status"]
        return gateway.parse(row["result"]) or {}, None
    async def section(name, tool):
        items, cursor, code = [], None, None
        for page in range(5):  # follow the cursor until the section's cap
            data, code = await read(tool, {"limit": ALL["pageSize"], **({"cursor": cursor} if cursor else {})}, f"{name}:{page}")
            if data is None: break
            items += [item for item in _items(data) if isinstance(item, dict)]
            cursor = data.get("nextCursor") or data.get("next_cursor")
            if not cursor or len(items) >= ALL["perSection"]: break
        return [(name, None, item) for item in items[:ALL["perSection"]]], ({name: code} if code else {}), bool(cursor)
    async def search(name, filters, label=None):
        data, code = await read("notion-search", {"query": "", "filters": filters, "page_size": 50}, f"{name}:{label or ''}")
        return [(name, label, item) for item in _items(data or {}) if isinstance(item, dict)], ({name: code} if code else {}), False
    async def teamspaces():
        data, code = await read("notion-get-teams", {}, "teams")
        if data is None: return [], {"teamspace": code}, False
        teams = [team for team in (data.get("joinedTeams") or []) if isinstance(team, dict) and team.get("id")][:ALL["teams"]]
        found = await asyncio.gather(*(search("teamspace", {"teamspace_ids": [str(team["id"])]}, str(team.get("name") or team.get("title") or "Teamspace")[:80]) for team in teams))
        return [row for rows, _, _ in found for row in rows], {key: value for _, codes, _ in found for key, value in codes.items()}, bool(data.get("hasMore"))
    parts = await asyncio.gather(*(section(name, tool) for name, tool in SECTION_TOOLS), teamspaces(), search("created", {"created_by_user_ids": ["me"]}))
    labels, seen, rows, failed, more = INTENTS["labels"]["sections"], set(), [], {}, False
    for found, codes, partial in parts:
        failed.update(codes); more |= partial
        for name, team, item in found:
            info = gateway.page_info(item) or {}
            identifier = info.get("id") or page_id(item.get("url")) or ""
            key = identifier or info.get("url") or info.get("title")
            if not key or key in seen: continue
            seen.add(key)
            rows.append({"id": identifier, "title": info.get("title"), "url": info.get("url"), "type": item.get("type"), "path": info.get("path"), "lastEdited": info.get("lastEdited") or item.get("timestamp"),
                         "section": team or labels.get(name, name)})
    more |= len(rows) > ALL["max"]
    rows = rows[:ALL["max"]]
    counts = {}
    for row in rows: counts[row["section"]] = counts.get(row["section"], 0) + 1
    message = f"Found {len(rows)} pages" + (f" ({', '.join(f'{count} {name}' for name, count in counts.items())})" if counts else "") + "."
    if more: message += f" There may be more than {len(rows)}; ask the user to narrow it to a teamspace, a parent page or a topic."
    if failed: message += " Some sections couldn't be read: " + ", ".join(f"{name} ({code})" for name, code in failed.items()) + "."
    return {"status": "task", "cardKind": "notion_list", "message": message,
            "card": {"kind": "notion_list", "intent": "all_pages", "items": rows, "sections": counts, "more": more, **({"failed": failed} if failed else {}), "untrustedData": True}}
async def run(uid, body):
    params = dict(body.params)
    spec = _check(body.intent, params)
    connection_id = params.pop("connectionId", None) or (str(body.connectionId) if body.connectionId else None)
    if body.intent == "pages": return await pages(uid, body, params, connection_id)
    if body.intent == "all_pages": return await all_pages(uid, body, connection_id)
    tool, args, summary = build(body.intent, params)
    response = await gateway.invoke(uid, connection_id, tool, args, body.operationId, intent=body.intent, extra={"summary": summary})
    row = response["action"]
    if row["readOnly"] and row["status"] == "succeeded":
        shaped = card(body.intent, row["result"])
        if shaped: response["card"] = shaped
    elif row["readOnly"] and row["status"] == "failed" and isinstance(row["result"], dict) and row["result"].get("code"):
        response["code"], response["message"] = row["result"]["code"], row["result"]["message"]
    response["cardKind"] = spec["card"]
    return response
