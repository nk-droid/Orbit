#!/usr/bin/env python3
"""Writes shared/fixtures/mcp-schemas/notion.json from Notion's *published* MCP tool reference (checked 22 Nov 2026).

IMPORTANT: this is not a live `tools/list` recording (`recorded: false`). Notion's server needs a signed-in workspace,
which this machine doesn't have. Task 1 of .kiro/specs/notion-integration records the real list and replaces this file.
Only the tools Orbit's intents use get detailed schemas; the rest accept any object, as an unknown schema would.
"""
import hashlib, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
S = lambda **kw: {"type": "string", **kw}
def obj(props, required=(), extra=False): return {"type": "object", "properties": props, "required": list(required), "additionalProperties": extra}
ANY = {"type": "object", "additionalProperties": True}
detailed = {
    "notion-search": (True, False, obj({"query": S(), "query_type": {"enum": ["internal", "user"]}, "filters": {"type": "object"}, "sort": {"enum": ["relevance", "last_edited", "created"]}, "page_url": S(), "data_source_url": S(), "teamspace_id": S(),
                                       "page_size": {"type": "integer", "minimum": 1, "maximum": 50}, "max_highlight_length": {"type": "integer", "minimum": 0, "maximum": 500}}, ["query"])),  # page_size, sort enum: live server, 22 Nov 2026
    "notion-connector-search": (True, False, obj({"question": S(), "keywords": {"type": "array", "items": S()}, "lookback": S(), "sources": {"type": "array", "items": S()}}, ["question"])),
    "notion-fetch": (True, False, obj({"id": S(), "include_file_urls": {"type": "boolean"}}, ["id"])),
    "notion-get-self": (True, False, obj({})),
    "notion-list-recent-pages": (True, False, obj({"limit": {"type": "integer", "minimum": 1, "maximum": 200}, "cursor": S()})),
    "notion-list-private-pages": (True, False, obj({"limit": {"type": "integer", "minimum": 1, "maximum": 200}, "cursor": S()})),
    "notion-get-comments": (True, False, obj({"page_id": S(), "include_resolved": {"type": "boolean"}}, ["page_id"])),
    "notion-query-data-sources": (True, False, obj({"data": obj({"mode": {"enum": ["rows", "view", "sql"]}, "data_source_url": S(), "view_url": S(), "query": S(), "filter": {"type": "object"}, "sort": {"type": "array"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["mode"])}, ["data"])),  # the `data` wrapper: live server, 29 Nov 2026
    "notion-create-pages": (False, False, obj({"pages": {"type": "array", "minItems": 1, "maxItems": 100, "items": obj({"properties": {"type": "object"}, "content": S(), "icon": S(), "cover": S(), "template_id": S()}, ["properties"], True)},
                                               "parent": {"type": "object"}, "creation_mode": {"enum": ["draft"]}, "allow_async": {"type": "boolean"}}, ["pages"])),
    "notion-update-page": (False, False, obj({"page_id": S(), "command": {"enum": ["update_properties", "update_content", "replace_content", "apply_template"]}, "properties": {"type": "object"},
                                              "content_updates": {"type": "array"}, "new_str": S(), "icon": S(), "cover": S(), "allow_async": {"type": "boolean"}}, ["page_id", "command"])),
    "notion-create-comment": (False, False, obj({"page_id": S(), "markdown": S(), "discussion_id": S(), "selection_with_ellipsis": S()}, ["page_id", "markdown"])),
    "notion-move-pages": (False, False, obj({"page_or_database_ids": {"type": "array", "items": S(), "maxItems": 100}, "new_parent": {"type": "object"}}, ["page_or_database_ids", "new_parent"])),
    "notion-delete-pages": (False, True, obj({"page_ids": {"type": "array", "items": S(), "minItems": 1, "maxItems": 20}, "user_confirmed": {"type": "boolean"}}, ["page_ids", "user_confirmed"])),
    "notion-calendar-create-events": (False, False, obj({"events": {"type": "array", "items": {"type": "object"}}}, ["events"], True)),
}
generic_read = ["notion-get-users", "notion-get-teams", "notion-list-shared-pages", "notion-list-favorite-pages", "notion-query-meeting-notes", "notion-get-tool-access", "notion-memory-search"]
generic_write = ["notion-duplicate-page", "notion-update-comment", "notion-create-database", "notion-restore-pages", "notion-create-meeting-note"]
generic_high = ["notion-delete-databases", "notion-calendar-cancel-events"]
blocked = ["notion-create-file-upload", "notion-spawn-session", "notion-upload-skill"]
tools = []
def add(name, read, destructive, schema):
    tools.append({"name": name, "readOnly": read, "destructive": destructive, "inputSchema": schema,
                  "schemaHash": hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()})
for name, (read, destructive, schema) in detailed.items(): add(name, read, destructive, schema)
for name in generic_read: add(name, True, False, ANY)
for name in generic_write + blocked: add(name, False, False, ANY)
for name in generic_high: add(name, False, True, ANY)
out = {"recorded": False, "source": "Notion published MCP tool reference (developers.notion.com/guides/mcp), checked 22 Nov 2026; not a live tools/list recording",
       "endpoint": "https://mcp.notion.com/mcp", "tools": tools}
path = ROOT / "shared/fixtures/mcp-schemas/notion.json"
path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
print(f"wrote {path.relative_to(ROOT)} with {len(tools)} tools")
