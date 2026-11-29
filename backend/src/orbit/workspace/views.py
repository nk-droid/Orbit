"""Display views for Google read results, so a card shows mail, events, chat, document text or cells instead of raw JSON.

Built once when a read succeeds and stored next to the result (`result.view`). Mail and Chat reuse the curated card kinds
(mail_list, mail_thread, chat_messages). Everything else uses three generic kinds every client renders:

- rows:  {"kind": "rows", "title", "rows": [{"title", "detail", "meta", "url"}]}
- text:  {"kind": "text", "title", "text", "url", "linkLabel", "truncated"}
- table: {"kind": "table", "title", "rows": [[cell, ...], ...], "truncated"}
- file:  {"kind": "file", "title", "preview": {previewId, name, mimeType, kind, size, source, openUrl, expiresAt}} (files.py; clients fetch the content by previewId)

Links are kept only for https Google hosts the clients also allow (`LINK_HOSTS`). Unknown tools return None and the card
keeps its raw data view. All text is Google content: untrusted data, shown as plain text and screened before storage.
"""
from datetime import datetime
from urllib.parse import urlparse
from . import intents
from .display import clean
from .screening import screen

LINK_HOSTS = {"calendar.google.com", "www.google.com", "docs.google.com", "drive.google.com", "mail.google.com", "meet.google.com"}
MAX_ROWS = 50
TABLE_ROWS, TABLE_COLUMNS, CELL = 50, 12, 200


def link(value):
    if not isinstance(value, str): return None
    parts = urlparse(value)
    return value if parts.scheme == "https" and parts.hostname in LINK_HOSTS and not parts.username and parts.port in (None, 443) else None


def text(value, most=300): return clean(value)[:most]


def when(value) -> str:
    """{"dateTime": "2026-11-25T09:00:00+05:30"} -> "Tue 25 Nov, 09:00"; {"date": "2026-11-25"} -> "Tue 25 Nov (all day)"."""
    if not isinstance(value, dict): return ""
    if value.get("dateTime"):
        try: return datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")).strftime("%a %d %b, %H:%M")
        except ValueError: return text(value["dateTime"], 40)
    if value.get("date"):
        try: return datetime.fromisoformat(value["date"]).strftime("%a %d %b") + " (all day)"
        except ValueError: return text(value["date"], 20)
    return ""


def span(start, end) -> str:
    first, last = when(start), when(end)
    if not last or last == first: return first
    same_day = first[:10] == last[:10] and "," in first and "," in last
    return f"{first}–{last.split(', ', 1)[1]}" if same_day else f"{first} – {last}"


def rows(title, items, empty="Nothing to show."): return {"kind": "rows", "title": title, "rows": items[:MAX_ROWS], "truncated": len(items) > MAX_ROWS, **({"empty": empty} if not items else {})}


def event_row(e):
    meta = " · ".join(x for x in (text(e.get("location"), 120), (f"{len(e['attendees'])} guest" + ("" if len(e["attendees"]) == 1 else "s")) if e.get("attendees") else "") if x)
    return {"title": text(e.get("summary")) or "(no title)", "detail": span(e.get("start"), e.get("end")), "meta": meta, "url": link(e.get("htmlLink"))}


def size(value):
    if not isinstance(value, int): return ""
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB": return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024


def file_row(f):
    changed = when({"dateTime": f.get("modifiedTime")}) if f.get("modifiedTime") else ""
    meta = " · ".join(x for x in (text(f.get("owner"), 80), size(f.get("size")), "Shared" if f.get("shared") else "", "In trash" if f.get("trashed") else "") if x)
    return {"title": text(f.get("name")) or "(untitled)", "detail": " · ".join(x for x in (text(f.get("kind"), 40), f"changed {changed}" if changed else "") if x), "meta": meta, "url": link(f.get("url"))}


KNOWN = {"gmail": {"search_threads", "get_thread", "get_message", "list_labels", "list_drafts"}, "calendar": {"list_events", "get_event", "list_calendars", "query_free_busy"},
         "chat": {"search_conversations", "list_messages", "search_messages"}, "docs": {"read_doc"}, "sheets": {"get_values", "get_spreadsheet"}, "drive": {"search_files", "list_folder", "get_file", "read_file", "list_permissions"}}
EMPTY = {("gmail", "search_threads"): "No matching emails.", ("gmail", "list_labels"): "No labels.", ("gmail", "list_drafts"): "No drafts.", ("calendar", "list_events"): "No events.", ("calendar", "list_calendars"): "No calendars.",
         ("chat", "search_conversations"): "No matching chat spaces.", ("drive", "search_files"): "No matching files.", ("drive", "list_folder"): "This folder is empty.", ("drive", "list_permissions"): "Not shared with anyone."}
def build(uid, connection_id, service, tool, data, name=None):
    # An empty result can arrive with no structured content at all. List tools still get their own view (with an empty state), never the generic accounts card.
    if data in (None, {}, []) and tool in KNOWN.get(service, ()) and tool in ("search_threads", "list_labels", "list_drafts", "list_events", "list_calendars", "search_conversations", "list_messages", "search_messages", "search_files", "list_folder", "list_permissions"): data = {}
    if not isinstance(data, dict): return None
    view = None
    if service == "gmail":
        if tool == "search_threads": view = intents.threads(data)
        elif tool == "get_thread": view = {**intents.thread(data), "connectionId": connection_id}
        elif tool == "get_message": view = intents.thread({"id": data.get("threadId", ""), "messages": [data]})
        elif tool == "list_labels":
            view = rows("Gmail labels", [{"title": text(l.get("name")), "detail": "System label" if l.get("type") == "system" else "Your label", "meta": "", "url": None} for l in data.get("labels") or []])
        elif tool == "list_drafts":
            view = rows("Gmail drafts", [{"title": text((d.get("message") or {}).get("subject")) or "(no subject)", "detail": "To " + ", ".join((d.get("message") or {}).get("toRecipients") or []) if (d.get("message") or {}).get("toRecipients") else "No recipients yet",
                                           "meta": text((d.get("message") or {}).get("snippet"), 160), "url": "https://mail.google.com/mail/#drafts"} for d in data.get("drafts") or []])
    elif service == "calendar":
        if tool == "list_events": view = rows("Events", [event_row(e) for e in data.get("events") or []])
        elif tool == "get_event": view = rows("Event", [event_row(data)])
        elif tool in ("create_event", "update_event"): view = rows("Added to your calendar" if tool == "create_event" else "Event updated", [event_row(data)])
        elif tool == "list_calendars":
            view = rows("Calendars", [{"title": text(c.get("summary")), "detail": "Primary" if c.get("primary") else text(c.get("accessRole")), "meta": text(c.get("timeZone")), "url": None} for c in data.get("calendars") or []])
        elif tool == "query_free_busy":
            items = [{"title": f"Busy · {name if name != 'primary' else 'your calendar'}", "detail": span({"dateTime": b.get("start")}, {"dateTime": b.get("end")}), "meta": "", "url": None}
                     for name, value in (data.get("calendars") or {}).items() for b in (value.get("busy") or [])]
            view = rows("Busy times", items or [{"title": "Free for the whole range", "detail": span({"dateTime": data.get("timeMin")}, {"dateTime": data.get("timeMax")}), "meta": "", "url": None}])
    elif service == "chat":
        if tool == "search_conversations":
            spaces = intents.conversations(data, uid, connection_id)["conversations"]  # also remembers names for chat.send reviews
            kinds = {"SPACE": "Space", "GROUP_CHAT": "Group chat", "DIRECT_MESSAGE": "Direct message"}
            view = rows("Chat spaces", [{"title": s["name"], "detail": kinds.get(s["type"], s["type"].replace("_", " ").title()), "meta": ("Active " + when({"dateTime": s["lastActive"]})) if s["lastActive"] else "", "url": None} for s in spaces])
        elif tool in ("list_messages", "search_messages"): view = intents.chat_messages(data)
    elif service == "docs" and tool == "read_doc":
        view = {"kind": "text", "title": text(data.get("title")) or "Google Doc", "text": str(data.get("text") or "")[:20000], "url": link(data.get("url")), "linkLabel": "Open in Google Docs",
                "truncated": bool(data.get("truncated")) or len(str(data.get("text") or "")) > 20000}
    elif service == "docs" and tool in ("append_text", "replace_text"):
        count = data.get("occurrencesChanged")
        view = rows("Document updated", [{"title": text(name) or "Google Doc", "detail": "Text added" if tool == "append_text" else f"{count or 0} place{'' if count == 1 else 's'} changed", "meta": "", "url": link(data.get("url"))}])
    elif service == "sheets":
        if tool in ("update_values", "append_values"):
            view = rows("Sheet updated", [{"title": text(name) or "Google Sheet", "detail": f"{text(data.get('updatedRange'), 80)} · {data.get('updatedCells') or 0} cell{'' if data.get('updatedCells') == 1 else 's'}", "meta": "", "url": link(data.get("url"))}])
        if tool == "get_values":
            values = [[text(cell, CELL) for cell in row[:TABLE_COLUMNS]] for row in (data.get("values") or [])[:TABLE_ROWS] if isinstance(row, list)]
            view = {"kind": "table", "title": text(data.get("range")) or "Cells", "rows": values, "truncated": (data.get("rows") or 0) > TABLE_ROWS or any(len(r) > TABLE_COLUMNS for r in data.get("values") or [] if isinstance(r, list))}
        elif tool == "get_spreadsheet":
            view = rows(text(data.get("title")) or "Spreadsheet", [{"title": text(s.get("title")), "detail": f"{s.get('rows') or 0} rows × {s.get('columns') or 0} columns", "meta": "", "url": None} for s in data.get("sheets") or []])
            view["url"] = link(data.get("url"))
    elif service == "drive":
        if tool in ("search_files", "list_folder"):
            view = rows("Folder" if tool == "list_folder" else "Drive files", [file_row(f) for f in data.get("files") or []])
        elif tool == "get_file": view = rows(text(data.get("name")) or "Drive file", [file_row(data)])
        elif tool == "preview_file":
            from . import files
            # The view kind stays "file"; the record carries its own kind (image, pdf, doc, other).
            view = {"kind": "file", "title": text(data.get("name")) or "Drive file", "preview": files.create(uid, connection_id, "drive", {"fileId": data.get("fileId")}, data.get("name"), data.get("mimeType"), data.get("size"), link(data.get("url")))}
        elif tool == "read_file":
            if data.get("readable"):
                view = {"kind": "text", "title": text(data.get("name")) or "Drive file", "text": str(data.get("text") or "")[:20000], "url": link(data.get("url")),
                        "linkLabel": "Open in Google Drive", "truncated": bool(data.get("truncated")) or len(str(data.get("text") or "")) > 20000}
            else: view = rows(text(data.get("name")) or "Drive file", [{**file_row(data), "meta": text(data.get("note"), 200)}])
        elif tool == "list_permissions":
            roles = {"owner": "Owner", "organizer": "Manager", "fileOrganizer": "Content manager", "writer": "Editor", "commenter": "Commenter", "reader": "Viewer"}
            view = rows("Shared with", [{"title": text(p.get("displayName") or p.get("emailAddress") or p.get("domain") or ("Anyone with the link" if p.get("type") == "anyone" else p.get("type"))),
                                         "detail": roles.get(p.get("role"), text(p.get("role"))), "meta": text(p.get("emailAddress")) if p.get("displayName") else "", "url": None} for p in data.get("permissions") or []])
    if view is not None and view.get("kind") == "rows" and not view["rows"]: view["empty"] = EMPTY.get((service, tool), "Nothing to show.")
    if view is not None: screen(view)
    return view
