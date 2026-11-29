"""Notion MCP over Streamable HTTP with the official Python SDK (2025 handshake), a fresh session per call, and result clipping.
A 401 from MCP triggers one forced refresh and one retry; any later 401 means reconnect."""
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import re
import time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from orbit import limiter
from .config import POLICY, NotionError, endpoint
from .screening import screen
_catalogs = {}
def invalidate(uid, connection_id=None):
    for key in [key for key in _catalogs if key[0] == uid and (connection_id is None or key[1] == connection_id)]: _catalogs.pop(key, None)
def safe_error(error):
    if isinstance(error, NotionError): return error
    for child in getattr(error, "exceptions", ()):
        result = safe_error(child)
        if result.detail["code"] != "mcp_unavailable": return result
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        if code == 401: return NotionError("unauthorized", "Notion refused the connection’s token.", 401)
        if code == 403: return NotionError("no_access", "Notion refused this request. Orbit can only see pages you can see in Notion.", 403)
        if code == 429: return limiter.rate_limited(NotionError, "Notion is limiting requests. Wait a little before trying again.", limiter.wait_hint(error.response.headers))
    return NotionError("mcp_unavailable", "The Notion MCP service is unavailable. No result was confirmed.", 503)
@asynccontextmanager
async def _session(token):
    try:
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(25, read=120), follow_redirects=False) as client:
            async with streamable_http_client(endpoint(), http_client=client) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=120)) as mcp:
                    await mcp.initialize()
                    yield mcp
    except Exception as error: raise safe_error(error) from None
async def _with_token(uid, connection_id, work):
    async with limiter.slot("notion", uid, connection_id):  # one per-connection cap for every Notion call, refreshes included
        return await _with_token_now(uid, connection_id, work)
async def _with_token_now(uid, connection_id, work):
    from . import oauth
    token = await oauth.access_token(uid, connection_id)
    try: return await work(token)
    except NotionError as error:
        if error.detail["code"] != "unauthorized": raise
    token = await oauth.access_token(uid, connection_id, force=True)
    try: return await work(token)
    except NotionError as error:
        if error.detail["code"] == "unauthorized":
            oauth.mark_reconnect(uid, connection_id)
            raise NotionError("reconnect_required", "Reconnect this Notion workspace on the Notion workspaces card.", 401)
        raise
async def call_with_token(token, name, arguments):
    async with _session(token) as mcp:
        return await mcp.call_tool(name, arguments, read_timeout_seconds=timedelta(seconds=110))
async def _list(token):
    tools, cursor = [], None
    async with _session(token) as mcp:
        for _ in range(20):
            page = await mcp.list_tools(cursor=cursor)
            tools.extend(page.tools)
            if len(tools) > 500: raise NotionError("catalog_too_large", "Notion returned too many tools.", 502)
            cursor = page.nextCursor
            if not cursor: return tools
    raise NotionError("catalog_too_large", "Notion tool discovery did not finish.", 502)
async def catalog(uid, connection_id):
    return await _with_token(uid, connection_id, _list)
async def call(uid, connection_id, name, arguments):
    return await _with_token(uid, connection_id, lambda token: call_with_token(token, name, arguments))
async def cached_catalog(uid, connection_id, fresh=False):
    key = (uid, connection_id)
    hit = None if fresh else _catalogs.get(key)
    if hit and time.time() - hit[0] < POLICY["catalogTtlSeconds"]: return hit[1]
    tools = await catalog(uid, connection_id)
    _catalogs[key] = (time.time(), tools)
    return tools
async def get_tool(uid, connection_id, name, fresh=False):
    for attempt in ((fresh,) if fresh else (False, True)):
        for tool in await cached_catalog(uid, connection_id, fresh=attempt):
            if tool.name == name: return tool
    raise NotionError("tool_missing", "Notion doesn’t list that tool for this workspace. Discover the available tools first.", 404)
def tool_wait(value):
    """Notion's retry_after_seconds on a rate-limited tool result, or None."""
    structured = value.get("structuredContent") or {}
    error = structured.get("error") if isinstance(structured.get("error"), dict) else structured
    return limiter.wait_hint(value=error.get("retry_after_seconds")) if isinstance(error, dict) else None
def tool_error(value):
    """Maps a Notion tool error (isError with structuredContent.error or text) to an Orbit code and message, or None."""
    if not value.get("isError"): return None
    structured = value.get("structuredContent") or {}
    error = structured.get("error") if isinstance(structured.get("error"), dict) else structured
    code = str(error.get("code") or (error.get("additional_data") or {}).get("tool_error_code") or "")
    text = json.dumps(value.get("content", []), ensure_ascii=False).lower()
    if code == "rate_limited" or "rate limit" in text:
        wait = error.get("retry_after_seconds")
        return "rate_limited", "Notion is limiting requests" + (f"; try again in {int(wait)} seconds." if isinstance(wait, (int, float)) else "; try again shortly.")
    if "identifier must be a notion" in text:
        return "invalid_params", "That isn’t a Notion page ID or link. Find the page with intent=search, then call the tool again now with its id."
    if code in ("page_not_found", "object_not_found", "restricted_resource") or re.search(r"page_not_found|not found|no access|don.t have access", text):
        return "no_access", "Orbit can only see pages you can see in Notion. Ask for access in Notion, or check the link."
    if re.search(r"upgrade|business or enterprise|requires .*plan|notion ai", text) or code in ("upgrade_required", "plan_required"):
        return "plan_required", "This needs a Notion Business or Enterprise plan with Notion AI."
    return "tool_error", "Notion returned an error for this request."
def public_result(result):
    limit = POLICY["limits"]["resultText"]
    data = result.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(result, "model_dump") else dict(result)
    text, clipped, omitted = [], False, set()
    for part in data.get("content", []):
        if part.get("type") == "text":
            raw = str(part.get("text", "")); clipped |= len(raw) > limit
            text.append({"type": "text", "text": raw[:limit]})
        else: omitted.add(part.get("type", "unknown"))
    value = {"content": text, "structuredContent": data.get("structuredContent"), "isError": bool(data.get("isError")), "externalContent": True, "untrustedData": True, "truncated": clipped, "omittedContentTypes": sorted(omitted)}
    screen(value)
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(raw.encode()) > 128_000:
        value = {"content": [{"type": "text", "text": raw[:32000]}], "truncated": True, "isError": value["isError"], "externalContent": True, "untrustedData": True}
    return value
