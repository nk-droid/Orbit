"""GitHub remote MCP (Streamable HTTP, official SDK) with the §5.2 headers on every request, plus a small REST helper the
backend uses for review previews and checks (repository visibility, PR head SHA, checks, file blobs). REST results never go to
the model unclipped. A 401 forces one refresh and one retry; another 401 means reconnect."""
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import re
import time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from orbit import limiter
from .config import POLICY, GitHubError, api_base, endpoint
from .screening import screen
from .store import connection
_catalogs = {}
def invalidate(uid, connection_id=None):
    for key in [key for key in _catalogs if key[0] == uid and (connection_id is None or key[1] == connection_id)]: _catalogs.pop(key, None)
def headers(read_only):
    """Toolsets from config, lockdown always on, read-only for read-only connections, insiders never."""
    value = {"X-MCP-Toolsets": ",".join(POLICY["toolsets"]), **POLICY["headers"]}
    if read_only: value[POLICY["readOnlyHeader"]] = "true"
    return value
def _status_error(response):
    code, head = response.status_code, {key.lower(): value for key, value in response.headers.items()}
    if code == 401: return GitHubError("unauthorized", "GitHub refused the connection’s token.", 401)
    if "x-github-sso" in head: return GitHubError("sso_required", "Sign in to the organization’s SSO on GitHub, then try again.", 403)
    if code == 429 or (code == 403 and head.get("x-ratelimit-remaining") == "0"):
        reset = head.get("x-ratelimit-reset")
        when = f" after {time.strftime('%H:%M', time.localtime(int(reset)))}" if reset and reset.isdigit() else " later"
        return limiter.rate_limited(GitHubError, f"GitHub is limiting requests. Try again{when}.", limiter.wait_hint(head))
    if code in (403, 404): return GitHubError("installation_required", "GitHub didn’t allow this. The Orbit app may not be installed on this repository or organization; ask an admin, or install it if you are one.", 403)
    return GitHubError("mcp_unavailable", "The GitHub service is unavailable. No result was confirmed.", 503)
def safe_error(error):
    if isinstance(error, GitHubError): return error
    for child in getattr(error, "exceptions", ()):
        result = safe_error(child)
        if result.detail["code"] != "mcp_unavailable": return result
    if isinstance(error, httpx.HTTPStatusError): return _status_error(error.response)
    return GitHubError("mcp_unavailable", "The GitHub MCP service is unavailable. No result was confirmed.", 503)
@asynccontextmanager
async def _session(token, read_only):
    try:
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}", **headers(read_only)}, timeout=httpx.Timeout(25, read=120), follow_redirects=False) as client:
            async with streamable_http_client(endpoint(), http_client=client) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=120)) as mcp:
                    await mcp.initialize()
                    yield mcp
    except Exception as error: raise safe_error(error) from None
async def _with_token(uid, connection_id, work):
    async with limiter.slot("github", uid, connection_id):  # one per-connection cap for every GitHub call, REST previews and refreshes included
        return await _with_token_now(uid, connection_id, work)
async def _with_token_now(uid, connection_id, work):
    from . import oauth
    read_only = bool(connection(uid, connection_id)["read_only"])
    token = await oauth.access_token(uid, connection_id)
    try: return await work(token, read_only)
    except GitHubError as error:
        if error.detail["code"] != "unauthorized": raise
    token = await oauth.access_token(uid, connection_id, force=True)
    try: return await work(token, read_only)
    except GitHubError as error:
        if error.detail["code"] == "unauthorized":
            oauth.mark_reconnect(uid, connection_id)
            raise GitHubError("reconnect_required", "Reconnect this GitHub account on the GitHub accounts card.", 401)
        raise
async def call_with_token(token, read_only, name, arguments):
    async with _session(token, read_only) as mcp:
        return await mcp.call_tool(name, arguments, read_timeout_seconds=timedelta(seconds=110))
async def list_with_token(token, read_only):
    tools, cursor = [], None
    async with _session(token, read_only) as mcp:
        for _ in range(20):
            page = await mcp.list_tools(cursor=cursor)
            tools.extend(page.tools)
            if len(tools) > 500: raise GitHubError("catalog_too_large", "GitHub returned too many tools.", 502)
            cursor = page.nextCursor
            if not cursor: return tools
    raise GitHubError("catalog_too_large", "GitHub tool discovery did not finish.", 502)
async def call(uid, connection_id, name, arguments):
    return await _with_token(uid, connection_id, lambda token, read_only: call_with_token(token, read_only, name, arguments))
async def cached_catalog(uid, connection_id, fresh=False):
    key = (uid, connection_id)
    hit = None if fresh else _catalogs.get(key)
    if hit and time.time() - hit[0] < POLICY["catalogTtlSeconds"]: return hit[1]
    tools = await _with_token(uid, connection_id, list_with_token)
    _catalogs[key] = (time.time(), tools)
    return tools
async def get_tool(uid, connection_id, name, fresh=False):
    for attempt in ((fresh,) if fresh else (False, True)):
        for tool in await cached_catalog(uid, connection_id, fresh=attempt):
            if tool.name == name: return tool
    raise GitHubError("tool_missing", "GitHub doesn’t list that tool for this account. Discover the available tools first.", 404)
async def rest_with_token(token, path):
    from .oauth import API_HEADERS, client
    async with client() as http:
        response = await http.get(api_base() + path, headers={**API_HEADERS, "Authorization": f"Bearer {token}"})
    if response.status_code == 404: return None
    if response.status_code >= 400: raise _status_error(response)
    return response.json()
async def rest(uid, connection_id, path):
    """GET on the REST API with the connection's user token: JSON, or None for 404. Used only for previews and checks."""
    return await _with_token(uid, connection_id, lambda token, read_only: rest_with_token(token, path))
def tool_error(value):
    """Maps a GitHub tool error (isError results) to an Orbit code and message, or None."""
    if not value.get("isError"): return None
    text = json.dumps(value.get("content", []), ensure_ascii=False).lower()
    if re.search(r"saml|\bsso\b|single sign-on", text): return "sso_required", "Sign in to the organization’s SSO on GitHub, then try again."
    if re.search(r"rate limit|secondary rate", text): return "rate_limited", "GitHub is limiting requests. Wait a little before trying again."
    if re.search(r"resource not accessible by integration|not installed|installation", text):
        return "installation_required", "The Orbit app isn’t installed on this repository or organization. Ask an admin, or install it if you are one."
    if re.search(r"\b404\b|not found", text): return "not_found", "GitHub couldn’t find that, or this account can’t see it."
    if re.search(r"\b401\b|bad credentials", text): return "reconnect_required", "Reconnect this GitHub account on the GitHub accounts card."
    return "tool_error", "GitHub returned an error for this request."
def public_result(result, tail=False):
    """Text clipped to the limit; `tail` keeps the end (job logs), otherwise the start."""
    limit = POLICY["limits"]["resultText"]
    data = result.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(result, "model_dump") else dict(result)
    text, clipped, omitted = [], False, set()
    for part in data.get("content", []):
        if part.get("type") == "text":
            raw = str(part.get("text", "")); clipped |= len(raw) > limit
            text.append({"type": "text", "text": raw[-limit:] if tail else raw[:limit]})
        elif part.get("type") == "resource" and isinstance((part.get("resource") or {}).get("text"), str):  # file contents; binary blobs stay omitted
            raw = part["resource"]["text"]; clipped |= len(raw) > POLICY["limits"]["fileChars"]
            text.append({"type": "resource", "text": raw[:POLICY["limits"]["fileChars"]]})
        else: omitted.add(part.get("type", "unknown"))
    value = {"content": text, "structuredContent": data.get("structuredContent"), "isError": bool(data.get("isError")), "externalContent": True, "untrustedData": True, "truncated": clipped, "omittedContentTypes": sorted(omitted)}
    screen(value)
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(raw.encode()) > 128_000:
        value = {"content": [{"type": "text", "text": raw[:32000]}], "truncated": True, "isError": value["isError"], "externalContent": True, "untrustedData": True}
    return value
