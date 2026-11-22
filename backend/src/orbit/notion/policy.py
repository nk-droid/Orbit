"""Risk tiers for Notion tools (spec §5.3) and the shared-location guard (§8.2). Tiers only go up at run time, never down."""
import json
import re
import time
from .config import POLICY
from .store import database
ORDER = {"read": 0, "write": 1, "high": 2, "blocked": 3}
def base_tier(tool):
    name, notes = tool.name, tool.annotations
    if name in POLICY["blocked"]: return "blocked"
    read = name in POLICY["read"] and not (notes and notes.readOnlyHint is False)
    tier = "read" if read else "high" if name in POLICY["high"] else "write"
    if notes and notes.destructiveHint is True and ORDER[tier] < ORDER["high"]: tier = "high"
    return tier
def raise_to(tier, value): return value if ORDER[value] > ORDER[tier] else tier
_ID_KEYS = ("page_id", "pageId", "id", "database_id", "data_source_id", "block_id", "teamspace_id", "parent_id", "new_parent_id")
def targets(arguments):
    """Page, database and parent IDs or URLs a write touches, in argument order (best effort across tool schemas)."""
    found = []
    def add(value):
        if isinstance(value, str) and value and value not in found and len(value) <= 300: found.append(value)
    def visit(value, depth=0):
        if depth > 4: return
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _ID_KEYS or key in ("data_source_url", "url"): add(item)
                elif key in ("parent", "new_parent", "destination") and isinstance(item, (dict, str)):
                    add(item) if isinstance(item, str) else visit(item, depth + 1)
                elif key in POLICY["bulkKeys"] and isinstance(item, list):
                    for entry in item: add(entry) if isinstance(entry, str) else visit(entry, depth + 1)
        elif isinstance(value, list):
            for item in value: visit(item, depth + 1)
    visit(arguments)
    return found
def count(arguments):
    """How many pages or rows a write affects: the longest list under a bulk key (one when there is none)."""
    best = 1
    for key in POLICY["bulkKeys"]:
        value = arguments.get(key)
        if isinstance(value, list): best = max(best, len(value))
    return best
def attendees(arguments):
    raw = json.dumps(arguments, ensure_ascii=False)
    return sorted(set(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", raw)))
def location(info):
    """private, shared or unknown, from a fetched page's path (task 1 of the spec confirms which fields Notion returns)."""
    if not info: return "unknown"
    path = info.get("path")
    first = (path[0] if isinstance(path, list) and path else str(path or "").split("›")[0].split("/")[0]).strip() if path else ""
    if first and first in POLICY["guard"]["privateRoots"]: return "private"
    if info.get("teamspace") or info.get("shared") or info.get("public") or (first and first not in POLICY["guard"]["privateRoots"]): return "shared"
    return "unknown"
def note_private_read(uid):
    with database() as db: db.execute("INSERT INTO notion_private_reads VALUES (?,?) ON CONFLICT(uid) DO UPDATE SET read_at=excluded.read_at", (uid, time.time()))
def recent_private_read(uid):
    with database() as db: row = db.execute("SELECT read_at FROM notion_private_reads WHERE uid=?", (uid,)).fetchone()
    return bool(row and row["read_at"] > time.time() - POLICY["guard"]["windowSeconds"])
def resolve(uid, tool, arguments, infos):
    """The run-time tier and the review warnings. `infos` maps each target to its fetched info (or None)."""
    tier, warnings, name = base_tier(tool), [], tool.name
    if tier in ("read", "blocked"): return tier, warnings
    places = [location(infos.get(target)) for target in targets(arguments)] or ["unknown"]
    if count(arguments) > POLICY["bulkLimit"]:
        tier = raise_to(tier, "high"); warnings.append(f"This changes more than {POLICY['bulkLimit']} pages or rows.")
    if name in POLICY["moveTools"] and any(place != "private" for place in places[-1:]):
        tier = raise_to(tier, "high"); warnings.append("Moved pages take the new location’s sharing, so teammates may see them.")
    if name in POLICY["calendarAttendeeTools"] and attendees(arguments):
        tier = raise_to(tier, "high"); warnings.append("This invites attendees, who will get Notion Calendar notices.")
    if name in POLICY["guard"]["sharedLocationTools"] and recent_private_read(uid) and any(place != "private" for place in places):
        tier = raise_to(tier, "high"); warnings.append(POLICY["guard"]["warning"])
    return tier, warnings
