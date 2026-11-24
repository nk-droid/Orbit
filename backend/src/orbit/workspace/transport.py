from contextlib import asynccontextmanager
import os
from datetime import timedelta
import json
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from orbit import limiter
from . import auth
from .screening import screen
from .config import SERVICES, WorkspaceError
from . import rest


def mode() -> str:
    """rest (default): Google's generally available REST APIs through rest.py. mcp: Google's remote MCP servers, which need
    the project to be in the Google Workspace Developer Preview."""
    return "mcp" if os.getenv("ORBIT_GOOGLE_TRANSPORT", "rest").strip().lower() == "mcp" else "rest"
@asynccontextmanager
async def slot(uid, connection_id):
    """The account's Google slot (spec: parallel-tools §4.3); an approved run already holds its own."""
    if limiter.in_approved_run("google"): yield; return
    async with limiter.slot("google", uid, connection_id): yield


def safe_error(error):
    if isinstance(error, WorkspaceError): return error
    errors = getattr(error, "exceptions", ())
    for child in errors:
        result = safe_error(child)
        if result.detail["code"] != "mcp_unavailable": return result
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        if code == 401: return WorkspaceError("reconnect_required", "Google needs this account to be reconnected.", 401)
        if code == 403: return WorkspaceError("google_access_required", "Google MCP access is unavailable for this account or project. Check preview access, API enablement, the AI-agent OAuth client setting, and granted permissions.", 403)
        if code == 429: return limiter.rate_limited(WorkspaceError, "Google is rate limiting requests. Wait before trying again.", limiter.wait_hint(error.response.headers))
    return WorkspaceError("mcp_unavailable", "The Google MCP service is unavailable. No success was confirmed.", 503)

@asynccontextmanager
async def session(uid, connection_id, service, elicitation=None):
    """Reads and discovery hold one of the account's Google slots (spec: parallel-tools §4.3). An approved change, which may
    wait on the user's confirmation (elicitation), holds the separate approved-run slot instead, taken in gateway.run."""
    if limiter.in_approved_run("google"):
        async with _session(uid, connection_id, service, elicitation) as mcp: yield mcp
        return
    async with limiter.slot("google", uid, connection_id):
        async with _session(uid, connection_id, service, elicitation) as mcp: yield mcp
@asynccontextmanager
async def _session(uid, connection_id, service, elicitation):
    if not SERVICES[service].get("endpoint"):
        raise WorkspaceError("unsupported", f"{SERVICES[service]['label']} has no Google MCP server; it works with Orbit's REST tools (ORBIT_GOOGLE_TRANSPORT=rest).", 409)
    token = await auth.access_token(uid,connection_id)
    try:
        async with httpx.AsyncClient(headers={"Authorization":f"Bearer {token}"},timeout=httpx.Timeout(25,read=330),follow_redirects=False) as client:
            async with streamable_http_client(SERVICES[service]["endpoint"],http_client=client) as (read,write,_):
                async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=330),elicitation_callback=elicitation) as mcp:
                    await mcp.initialize()
                    yield mcp
    except Exception as error: raise safe_error(error) from None

async def catalog(uid, connection_id, service):
    if mode() == "rest": return rest.catalog(service)
    tools = []
    async with session(uid,connection_id,service) as mcp:
        cursor = None
        for _ in range(20):
            page = await mcp.list_tools(cursor=cursor)
            tools.extend(page.tools)
            if len(tools) > 500: raise WorkspaceError("catalog_too_large", "Google returned too many tools.", 502)
            cursor = page.nextCursor
            if not cursor: return tools
    raise WorkspaceError("catalog_too_large", "Google tool discovery did not finish.", 502)

async def call(uid, connection_id, service, name, arguments, elicitation):
    if mode() == "rest":
        async with slot(uid, connection_id): return await rest.call(uid, connection_id, service, name, arguments)
    async with session(uid,connection_id,service,elicitation) as mcp:
        return await mcp.call_tool(name,arguments)

def public_result(result):
    data = result.model_dump(mode="json",by_alias=True,exclude_none=True)
    text = []; clipped = False; omitted = set()
    for part in data.get("content",[]):
        if part.get("type") == "text":
            raw_text = str(part.get("text","")); clipped |= len(raw_text)>64000
            text.append({"type":"text","text":raw_text[:64000]})
        else: omitted.add(part.get("type","unknown"))
    value = {"content":text,"structuredContent":data.get("structuredContent"),"isError":bool(data.get("isError")),"externalContent":True,"untrustedData":True,"truncated":clipped,"omittedContentTypes":sorted(omitted)}
    screen(value)
    raw = json.dumps(value,ensure_ascii=False,allow_nan=False)
    if len(raw.encode()) > 128_000:
        value = {"content":[{"type":"text","text":raw[:32000]}],"truncated":True,"isError":value["isError"],"externalContent":True,"untrustedData":True}
    return value
