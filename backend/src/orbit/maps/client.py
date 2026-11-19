"""Streamable HTTP MCP session to mapstools.googleapis.com with a server-held API key, a tool allowlist and a schema check."""
import asyncio
import hashlib
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
import httpx
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from . import CONFIG, ROOT, MapsError
log = logging.getLogger("orbit.maps")
FIXTURE = json.loads((ROOT / "shared/fixtures/mcp-schemas/mapstools.json").read_text())
EXPECTED = {row["name"]: row["schemaHash"] for row in FIXTURE["tools"]}
ALLOWED = set(CONFIG["tools"].values()) | set(CONFIG["internalTools"])
_catalog = {"at": 0.0, "tools": {}}
_warned: set[str] = set()
def api_key() -> str:
    key = os.getenv("ORBIT_MAPS_API_KEY", "").strip()
    if not key: raise MapsError("not_configured", "Google Maps isn't set up for this Orbit installation yet.", 503)
    return key
def canonical(value) -> str: return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def schema_hash(schema) -> str: return hashlib.sha256(canonical(schema).encode()).hexdigest()
@asynccontextmanager
async def session():
    """Tests replace this with an in-memory connection to a fake server."""
    key = api_key()
    try:
        async with httpx.AsyncClient(headers={"X-Goog-Api-Key": key}, timeout=httpx.Timeout(15, read=30), follow_redirects=False) as http:
            async with streamable_http_client(os.getenv("ORBIT_MAPS_ENDPOINT", CONFIG["endpoint"]), http_client=http) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as mcp:
                    await mcp.initialize(); yield mcp
    except MapsError: raise
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        for child in getattr(error, "exceptions", ()):
            status = status or getattr(getattr(child, "response", None), "status_code", None)
        if status in (401, 403): raise MapsError("maps_access", "Google Maps rejected Orbit's API key. Check the key's restrictions and that the Maps Experience agent tools API is enabled.", 503) from None
        if status == 429: raise MapsError("rate_limited", "Google Maps is rate limiting requests. Try again shortly.", 429) from None
        raise MapsError("maps_unavailable", "Google Maps is unavailable right now.", 503) from None
async def tools(mcp, refresh=False) -> dict:
    if not refresh and _catalog["tools"] and time.time() - _catalog["at"] < 600: return _catalog["tools"]
    found = {}; cursor = None
    for _ in range(5):
        page = await mcp.list_tools(cursor=cursor)
        found.update({tool.name: tool for tool in page.tools})
        cursor = page.nextCursor
        if not cursor: break
    _catalog.update(at=time.time(), tools=found); return found
def reset_cache(): _catalog.update(at=0.0, tools={}); _warned.clear()
def check(tool, arguments):
    """The tool must exist, must accept our arguments, and (once recorded from a live server) must have the recorded schema."""
    if tool is None: raise MapsError("unsupported", "Google Maps no longer offers the tool Orbit needs. The Maps tool needs an update.", 502)
    live = schema_hash(tool.inputSchema)
    if live != EXPECTED.get(tool.name):
        if FIXTURE.get("recorded"): raise MapsError("unsupported", f"Google changed the {tool.name} tool's fields, so Orbit won't call it until it is updated.", 502)
        if tool.name not in _warned: _warned.add(tool.name); log.warning("Maps tool %s differs from the published reference; record the live schema (spec task 2).", tool.name)
    try:
        Draft202012Validator.check_schema(tool.inputSchema); Draft202012Validator(tool.inputSchema).validate(arguments)
    except (ValidationError, SchemaError):
        raise MapsError("unsupported", f"Orbit's {tool.name} request doesn't match Google's current tool fields.", 502) from None
def unwrap(error):
    """MCP sessions run in task groups, so our own errors can arrive wrapped in an exception group."""
    if isinstance(error, MapsError): return error
    for child in getattr(error, "exceptions", ()):
        found = unwrap(child)
        if found: return found
    return None
async def call(name: str, arguments: dict):
    """One allow-listed tool call with camelCase arguments. Returns the MCP CallToolResult."""
    try: return await _call(name, arguments)
    except Exception as error:
        found = unwrap(error)
        if found: raise found from None
        raise
async def _call(name: str, arguments: dict):
    if name not in ALLOWED: raise MapsError("tool_not_allowed", "That Maps tool isn't available.", 400)
    async with session() as mcp:
        catalog = await tools(mcp)
        tool = catalog.get(name)
        arguments = conform(arguments, tool.inputSchema if tool else None)
        check(tool, arguments)
        try: result = await asyncio.wait_for(mcp.call_tool(name, arguments), timeout=30)
        except asyncio.TimeoutError: raise MapsError("maps_unavailable", "Google Maps took too long to answer.", 504) from None
    if result.isError: raise MapsError("maps_error", "Google Maps couldn't answer that request.", 502)
    return result
def _forms(key: str):
    snake = "".join("_" + c.lower() if c.isupper() else c for c in key)
    parts = snake.split("_"); camel = parts[0] + "".join(p.title() for p in parts[1:])
    return (key, snake, camel)
def conform(value, schema):
    """Orbit writes camelCase (Google's published reference). Google's tool descriptions use snake_case, so rename each key to
    whichever form the live input schema declares at that level. Keys the schema doesn't know are kept as they are."""
    if isinstance(value, list):
        item = (schema or {}).get("items") if isinstance(schema, dict) else None
        return [conform(entry, item) for entry in value]
    if not isinstance(value, dict): return value
    props = (schema or {}).get("properties", {}) if isinstance(schema, dict) else {}
    out = {}
    for key, entry in value.items():
        name = next((form for form in _forms(key) if form in props), key)
        out[name] = conform(entry, props.get(name))
    return out
