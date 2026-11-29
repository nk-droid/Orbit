"""Finds the Notion page or database a name means. Models send a page's title, or a link they made up, where Notion needs an ID,
and don't recover from the error (seen live, 29 Nov 2026). Only one page with exactly that name is ever used; anything else goes
back as a question with the real names and IDs. Changes are still reviewed by the user, and the review names the page."""
import re
from urllib.parse import unquote, urlsplit
from . import gateway, transport
from .config import NotionError
HEX = r"[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}"
def _key(title): return " ".join(re.findall(r"\w+", str(title or "").casefold()))
def _slug(url):
    """The words in a Notion link before its ID: notion.so/Getting-Started-9742… is "Getting Started"."""
    last = unquote(urlsplit(url).path).rstrip("/").rsplit("/", 1)[-1]
    return re.sub(rf"-?{HEX}$", "", last).replace("-", " ").strip()
async def _rows(uid, connection_id, tool, arguments):
    try: value = transport.public_result(await transport.call(uid, connection_id, tool, arguments))
    except NotionError as error:
        if error.detail["code"] in ("reconnect_required", "rate_limited"): raise
        return []
    data = {} if value.get("isError") else gateway.parse(value) or {}
    rows = next((data[key] for key in ("results", "pages", "items") if isinstance(data.get(key), list)), [])
    return [row for row in rows if isinstance(row, dict)]
async def page(uid, connection_id, value, database=False):
    """The ID for a page ID, link or name. IDs and plain links are returned as they are; an unknown name is too, so Notion says why."""
    value = value.strip()
    if re.fullmatch(HEX, value) or value.startswith(("collection://", "view://")): return value
    from .store import resolve_connection
    cid, name = resolve_connection(uid, connection_id)["id"], value
    if re.match(r"https?://", value):
        name = _slug(value)
        if not name or await gateway.fetch_info(uid, cid, value): return value
    wanted, found = _key(name), {}
    if not wanted: return value
    for tool, arguments in (("notion-search", {"query": name}), ("notion-list-recent-pages", {"limit": 50})):
        for row in await _rows(uid, cid, tool, arguments):
            title, identifier = _key(row.get("title")), str(row.get("id") or "")
            if re.fullmatch(HEX, identifier) and title and (title == wanted or wanted in title or title in wanted): found.setdefault(identifier, row)
        exact = [identifier for identifier, row in found.items() if _key(row.get("title")) == wanted]
        if database: exact = [identifier for identifier in exact if found[identifier].get("type") in ("database", "data_source")] or exact
        if len(exact) == 1: return exact[0]
        if exact: break
    if not found: return value
    names = "; ".join(f"“{row.get('title')}” ({identifier})" for identifier, row in list(found.items())[:5])
    raise NotionError("invalid_params", (f"More than one page is called “{name[:120]}”: {names}. Ask the user which one, then use its id." if exact else
                      f"No page is called exactly “{name[:120]}”. Closest: {names}. If one is clearly meant, call the tool again now with its id; otherwise ask the user."), 422)
