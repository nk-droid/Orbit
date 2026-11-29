"""Google requests the way models write them, turned into the fields Orbit's tools take (seen live, 30 Nov 2026). Models send Google's
own API shape (resource.start.dateTime) and a file's name where its ID belongs, and give up on the error. Only meanings that can't be
anything else are accepted; a file is used only when exactly one has that name. Changes are still reviewed by the user, and the review
names the file. Applies to the REST tools only: their schemas are Orbit's own."""
import json
import re
from datetime import datetime, timedelta
from . import transport
from .config import WorkspaceError
KINDS = {"sheets": ("spreadsheetId", "application/vnd.google-apps.spreadsheet", "spreadsheet"), "docs": ("documentId", "application/vnd.google-apps.document", "document")}
WRAPPERS = ("resource", "event", "eventDetails", "requestBody", "body", "valueRange", "replaceAllText", "containsText")
_FILE = ("name", "title", "id", "url", "link", "file", "fileId", "fileName")
ALIASES = {
    "calendar": {"title": "summary", "name": "summary", "subject": "summary", "eventTitle": "summary", "notes": "description", "details": "description", "where": "location", "start": "startTime", "startDateTime": "startTime", "start_time": "startTime",
                 "startDate": "startTime", "from": "startTime", "timeMin": "startTime", "end": "endTime", "endDateTime": "endTime", "end_time": "endTime", "endDate": "endTime", "to": "endTime", "timeMax": "endTime", "timezone": "timeZone", "tz": "timeZone",
                 "guests": "attendees", "invitees": "attendees", "maxResults": "pageSize", "q": "fullText", "query": "fullText", "id": "eventId", "calendar": "calendarId"},
    "sheets": {**{key: "spreadsheetId" for key in (*_FILE, "spreadsheet", "spreadsheetName", "spreadsheetTitle", "sheetName", "spreadsheetUrl")}, **{key: "range" for key in ("cell", "a1Range", "a1", "cellRange", "cells", "rangeName")},
               **{key: "values" for key in ("value", "data", "rows", "row", "newValue")}},
    "docs": {**{key: "documentId" for key in (*_FILE, "document", "documentName", "documentTitle", "docId", "docName", "documentUrl")}, **{key: "text" for key in ("content", "paragraph", "textToAppend", "line")},
             **{key: "find" for key in ("findText", "oldText", "old", "search", "textToFind", "searchText")}, **{key: "replace" for key in ("replaceText", "replaceWith", "newText", "new", "replacement", "replacementText")}}}
def _flat(arguments, known):
    """Lifts the fields of Google's own wrappers (resource, requestBody, valueRange, …) to the top, when nothing there has the same name."""
    out = dict(arguments)
    for _ in range(4):
        wrapper = next((key for key in WRAPPERS if isinstance(out.get(key), dict) and key not in known), None)
        if wrapper is None: return out
        inner = out.pop(wrapper)
        if wrapper == "containsText": inner = {"find": inner.get("text"), **({"matchCase": inner["matchCase"]} if "matchCase" in inner else {})}
        if set(inner) & set(out): return {**out, wrapper: inner}
        out.update(inner)
    return out
def _moment(value, out):
    """Google's {dateTime, timeZone} or {date} as the plain time Orbit takes."""
    if not isinstance(value, dict): return value
    if value.get("timeZone") and "timeZone" not in out: out["timeZone"] = value["timeZone"]
    return value.get("dateTime") or value.get("date") or value
def normalise(service, tool, arguments):
    known, aliases = tool.inputSchema.get("properties") or {}, ALIASES.get(service, {})
    source = _flat(arguments, known)
    out = {key: value for key, value in source.items() if key in known}
    for key, value in source.items():
        real = aliases.get(key)
        if key not in out: out[real if real in known and real not in out else key] = value
    for key in ("startTime", "endTime"):
        if key in out: out[key] = _moment(out[key], out)
    if "endTime" in known and "endTime" not in out and isinstance(out.get("startTime"), str):
        minutes = out.pop("durationMinutes", out.pop("duration", None))
        try:
            if isinstance(minutes, int) and 0 < minutes <= 1440: out["endTime"] = (datetime.fromisoformat(out["startTime"]) + timedelta(minutes=minutes)).isoformat()
            elif minutes is not None: out["durationMinutes"] = minutes
        except ValueError: out["durationMinutes"] = minutes
    if tool.name == "create_event" and "endTime" not in out and "durationMinutes" not in out and isinstance(out.get("startTime"), str) and "T" in out["startTime"]:
        try: out["endTime"] = (datetime.fromisoformat(out["startTime"]) + timedelta(hours=1)).isoformat()  # Google's own default; the review shows it
        except ValueError: pass
    if isinstance(out.get("attendees"), list) and "attendees" in known: out["attendees"] = [item.get("email") if isinstance(item, dict) else item for item in out["attendees"]]
    if "values" in known and "values" in out:
        values = out["values"]
        if not isinstance(values, list): values = [[values]]
        elif values and not any(isinstance(row, list) for row in values): values = [values]
        out["values"] = values
    if tool.name == "get_values" and "range" in known and "range" not in out: out["range"] = "A1:Z200"  # reading "the quote" needs no range
    return out
def _key(name): return " ".join(re.findall(r"\w+", str(name or "").casefold()))
def _refuse(message): return WorkspaceError("invalid_arguments", message, 422)
async def _file(uid, row, service, value):
    """(ID, name or None) for a file's ID, link or exact name."""
    field, mime, kind = KINDS[service]
    value = value.strip(); link = re.search(r"/d/([A-Za-z0-9_-]{20,})", value)
    if link: return link.group(1), None
    if re.fullmatch(r"[A-Za-z0-9_-]{25,}", value) and re.search(r"\d", value): return value, None
    if "drive" not in json.loads(row["services"]): raise _refuse(f"Orbit can look a {kind} up by name only when Google Drive is connected for this account. Use its link as {field}.")
    result = transport.public_result(await transport.call(uid, row["id"], "drive", "search_files", {"name": value, "mimeType": mime, "pageSize": 20}, None))
    files = [item for item in ((result.get("structuredContent") or {}).get("files") or []) if isinstance(item, dict) and item.get("fileId")]
    exact = [item for item in files if _key(item.get("name")) == _key(value)]
    if len(exact) == 1: return exact[0]["fileId"], exact[0]["name"]
    names = "; ".join(f"“{item.get('name')}” ({item['fileId']})" for item in (exact or files)[:5])
    if exact: raise _refuse(f"More than one {kind} is called “{value[:120]}”: {names}. Ask the user which one, then use its ID.")
    raise _refuse(f"No {kind} is called exactly “{value[:120]}”." + (f" Closest: {names}. If one is clearly meant, call the tool again now with its ID; otherwise ask the user." if names else " Ask the user for its exact name or link."))
async def arguments(uid, row, service, tool, given):
    """(the arguments Orbit's tool takes, the file's name when it was looked up)."""
    if transport.mode() != "rest" or service not in ALIASES: return given, None
    out, name = normalise(service, tool, given), None
    if tool.name in ("create_event", "update_event") and not out.get("timeZone"):  # Google would refuse it only after the user approved
        for key in ("startTime", "endTime"):
            value = out.get(key)
            if isinstance(value, str) and "T" in value and not re.search(r"(?:Z|[+-]\d\d:?\d\d)$", value): raise _refuse(f"{key} needs the user's UTC offset, like 2026-12-03T16:00:00+05:30. Correct it and call the tool again now.")
    field = KINDS.get(service, (None,))[0]
    if field and isinstance(out.get(field), str) and out[field].strip(): out[field], name = await _file(uid, row, service, out[field])
    return out, name
def fields(tool):
    need = set(tool.inputSchema.get("required") or [])
    return f"{tool.name} takes " + ", ".join(f"{key}{'' if key in need else '?'}" for key in (tool.inputSchema.get("properties") or {})) + " (? = optional). Correct the arguments and call it again now."
def _time(value):
    try: moment = datetime.fromisoformat(value)
    except (TypeError, ValueError): return str(value)
    return f"{moment.day} {moment:%B}" + (f", {moment.hour % 12 or 12}:{moment:%M %p}" if "T" in value else "")
def summary(service, tool, args, name):
    """What the change does in the user's words, for the question they answer. None keeps the general wording."""
    if any(key not in args for key in tool.inputSchema.get("required") or []) or tool.name in ("update_values", "append_values") and not isinstance(args.get("values"), list): return None
    text = lambda value, limit=80: (lambda v: v if len(v) <= limit else v[:limit] + "…")(" ".join(str(value).split()))
    where = f"“{text(name)}”" if name else f"this {KINDS[service][2]}" if service in KINDS else ""
    if tool.name == "create_event": return f"Add “{text(args['summary'])}” to your calendar on {_time(args['startTime'])}."
    if tool.name in ("update_values", "append_values"):
        rows = args["values"]; shown = ", ".join(str(cell) for row in rows[:2] for cell in row[:4]); more = "…" if len(rows) > 2 or any(len(row) > 4 for row in rows) else ""
        return f"Set {text(args['range'], 40)} to {text(shown)}{more} in {where}." if tool.name == "update_values" else f"Add a row with {text(shown)}{more} to {where}."
    if tool.name == "append_text": return f"Add “{text(args['text'])}” to {where}."
    if tool.name == "replace_text": return f"Replace “{text(args['find'], 60)}” with “{text(args['replace'], 60)}” in {where}."
    return None
