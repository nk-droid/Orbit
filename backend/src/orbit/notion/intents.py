"""Curated Notion intents (spec §5.4): simple parameters → one Notion tool, plus card shaping for reads."""
from .config import INTENTS, POLICY, NotionError
from . import gateway
LIMITS = POLICY["limits"]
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
                rows.append({"id": info.get("id"), "title": info.get("title"), "url": info.get("url"), "type": item.get("type"), "path": info.get("path"), "lastEdited": info.get("lastEdited")})
        text = "" if rows else _clip(gateway.text_of(value), 4000)
        return {"kind": "notion_list", "intent": name, "items": rows, **({"text": text} if text else {}), "untrustedData": True}
    if name == "page":
        info = gateway.page_info(data) or {}
        body = (data or {}).get("text") or (data or {}).get("content") or (data or {}).get("markdown") or gateway.text_of(value)
        return {"kind": "notion_page", "title": info.get("title") or "Notion page", "url": info.get("url"), "path": info.get("path"), "lastEdited": info.get("lastEdited"),
                "markdown": _clip(body if isinstance(body, str) else str(body), LIMITS["pageMarkdown"]), "untrustedData": True}
    if name == "comments":
        comments = []
        for item in _items(data)[-LIMITS["comments"]:]:
            if isinstance(item, dict): comments.append({"author": str(item.get("author") or item.get("created_by") or "")[:80], "text": _clip(str(item.get("text") or item.get("markdown") or item.get("content") or ""), 1000), "byYou": bool(item.get("by_you") or item.get("byYou"))})
        return {"kind": "notion_page", "title": "Comments", "comments": comments, **({} if comments else {"markdown": _clip(gateway.text_of(value), 4000)}), "untrustedData": True}
    return None
async def run(uid, body):
    params = dict(body.params)
    spec = _check(body.intent, params)
    connection_id = params.pop("connectionId", None) or (str(body.connectionId) if body.connectionId else None)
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
