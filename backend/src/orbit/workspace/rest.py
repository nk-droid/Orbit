"""Google Workspace through Google's generally available REST APIs (no Developer Preview needed).

The gateway, intents, review cards and screening were built around Google's remote MCP servers. This module offers the
same shape behind `transport.catalog` and `transport.call`: a fixed catalog of tools (names, descriptions, JSON input
schemas, a read-only hint) and results that look like an MCP CallToolResult (`content` text plus `structuredContent`).
Tool names and result fields follow Google's MCP servers where the gateway or intents depend on them (search_threads,
get_thread, search_conversations, list_messages, send_message, ...), so nothing above the transport changes.

Reads run straight away. Everything else is a write: the gateway turns it into a review that only a card control can
approve (`readTools` in shared/config/google-workspace.json decides which is which).
"""
import asyncio
import base64
import json
import re
from dataclasses import dataclass, field
from email.message import EmailMessage
from types import SimpleNamespace
from urllib.parse import quote
import httpx
from orbit import limiter
from . import auth
from .config import WorkspaceError

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
CHAT = "https://chat.googleapis.com/v1"
MAX_TEXT = 60_000


# ---------- tool catalog ----------
def S(description="", **extra): return {"type": "string", "description": description, **extra}
def I(description="", low=1, high=50): return {"type": "integer", "description": description, "minimum": low, "maximum": high}
def B(description=""): return {"type": "boolean", "description": description}
def A(items, description="", most=50): return {"type": "array", "items": items, "description": description, "maxItems": most}
def obj(properties, required=()): return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}
TIME = "RFC 3339 time, for example 2026-11-25T09:00:00+05:30."
ID = {"pattern": r"^[A-Za-z0-9_.@:/-]{1,300}$"}


@dataclass
class Tool:
    name: str
    description: str
    inputSchema: dict
    read: bool
    handler: object = field(repr=False)
    @property
    def annotations(self): return SimpleNamespace(readOnlyHint=self.read)


class Result:
    """Duck-types mcp.types.CallToolResult for transport.public_result."""
    def __init__(self, data, error=False):
        self.data, self.error = data, error
    def model_dump(self, **_):
        text = self.data if isinstance(self.data, str) else json.dumps(self.data, ensure_ascii=False)
        out = {"content": [{"type": "text", "text": text}], "isError": self.error}
        if not self.error and isinstance(self.data, dict): out["structuredContent"] = self.data
        return out


class Http:
    """One account's authorised client. Google's error reason is kept for tool results; tokens never leave this object."""
    def __init__(self, client: httpx.AsyncClient): self.client = client
    async def send(self, method, url, **kwargs):
        """One request with the body read in chunks and capped, so an upstream answer can't fill memory."""
        async with self.client.stream(method, url, **kwargs) as response:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_RESPONSE: raise WorkspaceError("google_unavailable", "Google's answer was too large to handle. No success was confirmed.", 502)
        return httpx.Response(response.status_code, headers={k: v for k, v in response.headers.items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")}, content=bytes(body), request=response.request)
    async def request(self, method, url, **kwargs):
        response = await self.send(method, url, **kwargs)
        if response.status_code == 401: raise WorkspaceError("reconnect_required", "Google needs this account to be reconnected.", 401)
        if response.status_code == 429: raise limiter.rate_limited(WorkspaceError, "Google is rate limiting requests. Wait before trying again.", limiter.wait_hint(response.headers))
        if response.status_code >= 300: raise GoogleRefused(response)  # redirects are never followed, so a 3xx is a failure
        return response.json() if response.content else {}
    async def get(self, url, **params): return await self.request("GET", url, params={k: v for k, v in params.items() if v is not None})
    async def post(self, url, body=None, **params): return await self.request("POST", url, json=body, params={k: v for k, v in params.items() if v is not None})
    async def patch(self, url, body, **params): return await self.request("PATCH", url, json=body, params={k: v for k, v in params.items() if v is not None})
    async def put(self, url, body, **params): return await self.request("PUT", url, json=body, params={k: v for k, v in params.items() if v is not None})
    async def delete(self, url): return await self.request("DELETE", url)


class GoogleRefused(Exception):
    """A 4xx/5xx from Google. Becomes an isError tool result carrying Google's own short reason."""
    def __init__(self, response):
        try: error = response.json().get("error", {})
        except ValueError: error = {}
        message = error.get("message") if isinstance(error, dict) else None
        self.status = response.status_code
        self.message = f"Google returned {response.status_code}: {str(message or response.reason_phrase)[:400]}"
        super().__init__(self.message)


ID_SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,1024}")
CALENDAR_SEGMENT = re.compile(r"[A-Za-z0-9_.@#+-]{1,1024}")  # primary, name@example.com, xyz@group.calendar.google.com, en.usa#holiday@group.v.calendar.google.com
SPACE_NAME = re.compile(r"spaces/[A-Za-z0-9_-]{1,128}")
THREAD_NAME = re.compile(r"spaces/[A-Za-z0-9_-]{1,128}/threads/[A-Za-z0-9_-]{1,128}")
MAX_RESPONSE = 10 * 1024 * 1024
class InvalidId(GoogleRefused):
    """An ID that isn't shaped like a Google ID is refused before any request, so it can't change the request path."""
    def __init__(self, label):
        self.status, self.message = 400, f"{label} isn't a valid Google ID, so no request was made."
        Exception.__init__(self, self.message)
def seg(value, label="id", pattern=ID_SEGMENT):
    """One URL path segment from an ID: allow-listed, then percent-encoded with nothing left unescaped (quote's default keeps '/')."""
    if not isinstance(value, str) or not pattern.fullmatch(value) or value.strip(".") == "": raise InvalidId(label)
    return quote(value, safe="")
def space_name(value, label="conversationId", pattern=SPACE_NAME):
    """A Chat resource name such as spaces/AAA, used as a multi-segment path and in filters."""
    if not isinstance(value, str) or not pattern.fullmatch(value): raise InvalidId(label)
    return value
# ---------- Gmail ----------
def _headers(message):
    return {h.get("name", "").lower(): h.get("value", "") for h in (message.get("payload") or {}).get("headers") or []}
def _split(value): return [part.strip() for part in re.split(r",(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", value or "") if part.strip()]
def _decode(data):
    try: return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    except Exception: return ""
def _bodies(part, out):
    mime = part.get("mimeType", "")
    data = (part.get("body") or {}).get("data")
    if part.get("filename"): out["attachments"].append({"filename": part["filename"][:200], "mimeType": str(part.get("mimeType") or "")[:120],
        "size": (part.get("body") or {}).get("size"), "attachmentId": (part.get("body") or {}).get("attachmentId"), "partId": part.get("partId")})
    elif data and mime == "text/plain" and not out["plain"]: out["plain"] = _decode(data)[:MAX_TEXT]
    elif data and mime == "text/html" and not out["html"]: out["html"] = _decode(data)[:200_000]
    for child in part.get("parts") or []: _bodies(child, out)
def _message(message, full=False):
    head = _headers(message)
    row = {"id": message.get("id", ""), "threadId": message.get("threadId", ""), "sender": head.get("from", ""), "subject": head.get("subject", ""),
           "date": head.get("date", ""), "snippet": message.get("snippet", ""), "labelIds": message.get("labelIds") or [],
           "toRecipients": _split(head.get("to")), "ccRecipients": _split(head.get("cc"))}
    if full:
        bodies = {"plain": "", "html": "", "attachments": []}
        _bodies(message.get("payload") or {}, bodies)
        row.update(plaintextBody=bodies["plain"], htmlBody=bodies["html"], attachments=bodies["attachments"][:20])
    return row
METADATA = ["From", "To", "Cc", "Subject", "Date"]
async def search_threads(http, a):
    listing = await http.get(f"{GMAIL}/threads", q=a.get("query"), maxResults=a.get("pageSize", 10), pageToken=a.get("pageToken"), includeSpamTrash=a.get("includeTrash"))
    async def one(item):
        data = await http.request("GET", f"{GMAIL}/threads/{seg(item['id'], 'id')}", params=[("format", "metadata")] + [("metadataHeaders", h) for h in METADATA])
        return {"id": data.get("id"), "messages": [_message(m) for m in data.get("messages") or []]}
    threads = await asyncio.gather(*(one(item) for item in (listing.get("threads") or [])[:25]))
    return {"threads": threads, "nextPageToken": listing.get("nextPageToken"), "resultCountEstimate": listing.get("resultSizeEstimate")}
async def get_thread(http, a):
    full = a.get("messageFormat", "FULL_CONTENT") != "MINIMAL"
    data = await http.get(f"{GMAIL}/threads/{seg(a['threadId'], 'threadId')}", format="full" if full else "metadata")
    return {"id": data.get("id"), "messages": [_message(m, full) for m in data.get("messages") or []]}
async def get_message(http, a): return _message(await http.get(f"{GMAIL}/messages/{seg(a['messageId'], 'messageId')}", format="full"), True)
async def list_labels(http, a):
    data = await http.get(f"{GMAIL}/labels")
    return {"labels": [{"id": l.get("id"), "name": l.get("name"), "type": l.get("type")} for l in data.get("labels") or []]}
async def list_drafts(http, a):
    data = await http.get(f"{GMAIL}/drafts", maxResults=a.get("pageSize", 10), pageToken=a.get("pageToken"))
    async def one(item):
        draft = await http.request("GET", f"{GMAIL}/drafts/{seg(item['id'], 'id')}", params=[("format", "metadata")] + [("metadataHeaders", h) for h in METADATA])
        return {"id": draft.get("id"), "message": _message(draft.get("message") or {})}
    return {"drafts": await asyncio.gather(*(one(item) for item in (data.get("drafts") or [])[:25])), "nextPageToken": data.get("nextPageToken")}
async def create_draft(http, a):
    email = EmailMessage()
    email["To"] = ", ".join(a["to"])
    if a.get("cc"): email["Cc"] = ", ".join(a["cc"])
    email["Subject"] = a["subject"]
    email.set_content(a["body"])
    message = {}
    if a.get("replyToMessageId"):
        original = await http.request("GET", f"{GMAIL}/messages/{seg(a['replyToMessageId'], 'replyToMessageId')}", params=[("format", "metadata"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References")])
        head = _headers(original)
        if head.get("message-id"):
            email["In-Reply-To"] = head["message-id"]
            email["References"] = (head.get("references", "") + " " + head["message-id"]).strip()
        message["threadId"] = original.get("threadId")
    message["raw"] = base64.urlsafe_b64encode(email.as_bytes()).decode()
    draft = await http.post(f"{GMAIL}/drafts", {"message": message})
    return {"draftId": draft.get("id"), "messageId": (draft.get("message") or {}).get("id"), "threadId": (draft.get("message") or {}).get("threadId"), "status": "draft_created"}
async def modify_labels(http, a):
    data = await http.post(f"{GMAIL}/threads/{seg(a['threadId'], 'threadId')}/modify", {"addLabelIds": a.get("addLabelIds") or [], "removeLabelIds": a.get("removeLabelIds") or []})
    return {"threadId": data.get("id"), "status": "labels_changed"}

ADDRESSES = A(S("Email address"), "Recipient email addresses", 20)
GMAIL_TOOLS = [
    Tool("search_threads", "Search Gmail threads with Gmail search syntax (from:, to:, subject:, is:unread, newer_than:2d). Returns each thread's messages with sender, subject, date, snippet and labels.",
         obj({"query": S("Gmail search query"), "pageSize": I("Threads to return", 1, 25), "pageToken": S("Page token from a previous result"), "includeTrash": B("Include spam and trash")}), True, search_threads),
    Tool("get_thread", "Read one Gmail thread: every message with sender, recipients, subject, date, plain text and HTML body, and attachment names.",
         obj({"threadId": S("Thread ID", **ID), "messageFormat": S("FULL_CONTENT or MINIMAL", enum=["FULL_CONTENT", "MINIMAL"])}, ["threadId"]), True, get_thread),
    Tool("get_message", "Read one Gmail message with its body and attachment names.", obj({"messageId": S("Message ID", **ID)}, ["messageId"]), True, get_message),
    Tool("list_labels", "List the account's Gmail labels.", obj({}), True, list_labels),
    Tool("list_drafts", "List Gmail drafts with recipients and subject.", obj({"pageSize": I("Drafts to return", 1, 25), "pageToken": S("Page token")}), True, list_drafts),
    Tool("create_draft", "Create a Gmail draft (needs the user's approval on the review card). Nothing is sent.",
         obj({"to": ADDRESSES, "cc": ADDRESSES, "subject": S("Subject", maxLength=300), "body": S("Plain text body", maxLength=20000), "replyToMessageId": S("Message ID this draft replies to", **ID)}, ["to", "subject", "body"]), False, create_draft),
    Tool("modify_labels", "Add or remove labels on a Gmail thread, for example remove UNREAD to mark it read (needs approval).",
         obj({"threadId": S("Thread ID", **ID), "addLabelIds": A(S("Label ID"), "Labels to add", 10), "removeLabelIds": A(S("Label ID"), "Labels to remove", 10)}, ["threadId"]), False, modify_labels),
]


# ---------- Calendar ----------
def _when(value, zone=None):
    if not isinstance(value, str) or not value: return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value): return {"date": value}
    return {"dateTime": value, **({"timeZone": zone} if zone else {})}
def _event(e):
    return {"eventId": e.get("id"), "summary": e.get("summary", ""), "description": (e.get("description") or "")[:4000], "location": e.get("location", ""),
            "start": e.get("start"), "end": e.get("end"), "status": e.get("status"), "htmlLink": e.get("htmlLink"),
            "organizer": (e.get("organizer") or {}).get("email"), "attendees": [{"email": x.get("email"), "responseStatus": x.get("responseStatus")} for x in (e.get("attendees") or [])[:50]],
            "hangoutLink": e.get("hangoutLink")}
def _calendar(a): return seg(a.get("calendarId") or "primary", "calendarId", CALENDAR_SEGMENT)
async def list_calendars(http, a):
    data = await http.get(f"{CALENDAR}/users/me/calendarList", maxResults=a.get("pageSize", 50), pageToken=a.get("pageToken"))
    return {"calendars": [{"calendarId": c.get("id"), "summary": c.get("summary"), "primary": bool(c.get("primary")), "timeZone": c.get("timeZone"), "accessRole": c.get("accessRole")} for c in data.get("items") or []], "nextPageToken": data.get("nextPageToken")}
async def list_events(http, a):
    data = await http.get(f"{CALENDAR}/calendars/{_calendar(a)}/events", timeMin=a.get("startTime"), timeMax=a.get("endTime"), q=a.get("fullText"), timeZone=a.get("timeZone"),
                          maxResults=a.get("pageSize", 25), pageToken=a.get("pageToken"), singleEvents="true", orderBy="startTime")
    return {"events": [_event(e) for e in data.get("items") or []], "timeZone": data.get("timeZone"), "nextPageToken": data.get("nextPageToken")}
async def get_event(http, a): return _event(await http.get(f"{CALENDAR}/calendars/{_calendar(a)}/events/{seg(a['eventId'], 'eventId')}"))
async def query_free_busy(http, a):
    ids = a.get("calendarIds") or ["primary"]
    data = await http.post(f"{CALENDAR}/freeBusy", {"timeMin": a["startTime"], "timeMax": a["endTime"], "timeZone": a.get("timeZone"), "items": [{"id": i} for i in ids]})
    return {"calendars": {k: {"busy": v.get("busy") or [], "errors": v.get("errors")} for k, v in (data.get("calendars") or {}).items()}, "timeMin": data.get("timeMin"), "timeMax": data.get("timeMax")}
def _event_body(a):
    body = {k: a[k] for k in ("summary", "description", "location") if a.get(k) is not None}
    if a.get("startTime"): body["start"] = _when(a["startTime"], a.get("timeZone"))
    if a.get("endTime"): body["end"] = _when(a["endTime"], a.get("timeZone"))
    if a.get("attendees") is not None: body["attendees"] = [{"email": x} for x in a["attendees"]]
    return body
async def create_event(http, a):
    return {**_event(await http.post(f"{CALENDAR}/calendars/{_calendar(a)}/events", _event_body(a), sendUpdates=a.get("sendUpdates", "none"))), "status_change": "created"}
async def update_event(http, a):
    return {**_event(await http.patch(f"{CALENDAR}/calendars/{_calendar(a)}/events/{seg(a['eventId'], 'eventId')}", _event_body(a), sendUpdates=a.get("sendUpdates", "none"))), "status_change": "updated"}
async def delete_event(http, a):
    await http.request("DELETE", f"{CALENDAR}/calendars/{_calendar(a)}/events/{seg(a['eventId'], 'eventId')}", params={"sendUpdates": a.get("sendUpdates", "none")})
    return {"eventId": a["eventId"], "status": "deleted"}

CAL = S("Calendar ID; primary when omitted", **ID)
EVENT_FIELDS = {"calendarId": CAL, "summary": S("Title", maxLength=500), "description": S("Description", maxLength=8000), "location": S("Location", maxLength=500),
                "startTime": S("Start: " + TIME + " Or a date (YYYY-MM-DD) for an all-day event."), "endTime": S("End, same form as startTime."),
                "timeZone": S("IANA time zone such as Asia/Kolkata"), "attendees": A(S("Email address"), "Guest email addresses", 50),
                "sendUpdates": S("Email guests: all, externalOnly or none", enum=["all", "externalOnly", "none"])}
CALENDAR_TOOLS = [
    Tool("list_calendars", "List the user's calendars.", obj({"pageSize": I("Calendars to return", 1, 100), "pageToken": S("Page token")}), True, list_calendars),
    Tool("list_events", "List events in a time range, earliest first, with recurring events expanded. Use startTime and endTime (" + TIME + ").",
         obj({"calendarId": CAL, "startTime": S("Range start: " + TIME), "endTime": S("Range end: " + TIME), "fullText": S("Text to search for"), "timeZone": S("IANA time zone for the answer"),
              "pageSize": I("Events to return", 1, 100), "pageToken": S("Page token")}), True, list_events),
    Tool("get_event", "Read one calendar event.", obj({"calendarId": CAL, "eventId": S("Event ID", **ID)}, ["eventId"]), True, get_event),
    Tool("query_free_busy", "Busy time blocks for one or more calendars in a range.",
         obj({"startTime": S("Range start: " + TIME), "endTime": S("Range end: " + TIME), "calendarIds": A(S("Calendar ID or email"), "Calendars; primary when omitted", 20), "timeZone": S("IANA time zone")}, ["startTime", "endTime"]), True, query_free_busy),
    Tool("create_event", "Create a calendar event (needs approval). Guests are not emailed unless sendUpdates is set.", obj(EVENT_FIELDS, ["summary", "startTime", "endTime"]), False, create_event),
    Tool("update_event", "Change fields of an existing event (needs approval). Only the given fields change.", obj({**EVENT_FIELDS, "eventId": S("Event ID", **ID)}, ["eventId"]), False, update_event),
    Tool("delete_event", "Delete a calendar event (needs approval).", obj({"calendarId": CAL, "eventId": S("Event ID", **ID), "sendUpdates": EVENT_FIELDS["sendUpdates"]}, ["eventId"]), False, delete_event),
]


# ---------- Docs ----------
def _doc_text(document):
    out = []
    def walk(content):
        for element in content or []:
            if "paragraph" in element:
                out.append("".join((run.get("textRun") or {}).get("content", "") for run in element["paragraph"].get("elements") or []))
            elif "table" in element:
                for row in element["table"].get("tableRows") or []:
                    cells = []
                    for cell in row.get("tableCells") or []:
                        before = len(out); walk(cell.get("content")); cells.append(" ".join(x.strip() for x in out[before:])); del out[before:]
                    out.append(" | ".join(cells) + "\n")
            elif "tableOfContents" in element: walk(element["tableOfContents"].get("content"))
    walk((document.get("body") or {}).get("content"))
    text = "".join(out)
    return text[:MAX_TEXT], len(text) > MAX_TEXT
async def read_doc(http, a):
    document = await http.get(f"{DOCS}/{seg(a['documentId'], 'documentId')}")
    text, clipped = _doc_text(document)
    return {"documentId": document.get("documentId"), "title": document.get("title", ""), "revisionId": document.get("revisionId"), "text": text, "truncated": clipped,
            "url": f"https://docs.google.com/document/d/{document.get('documentId')}/edit"}
async def append_text(http, a):
    await http.post(f"{DOCS}/{seg(a['documentId'], 'documentId')}:batchUpdate", {"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": ("\n" if a.get("newParagraph", True) else "") + a["text"]}}]})
    return {"documentId": a["documentId"], "status": "text_appended", "url": f"https://docs.google.com/document/d/{a['documentId']}/edit"}
async def replace_text(http, a):
    data = await http.post(f"{DOCS}/{seg(a['documentId'], 'documentId')}:batchUpdate", {"requests": [{"replaceAllText": {"containsText": {"text": a["find"], "matchCase": bool(a.get("matchCase"))}, "replaceText": a["replace"]}}]})
    changed = ((data.get("replies") or [{}])[0].get("replaceAllText") or {}).get("occurrencesChanged", 0)
    return {"documentId": a["documentId"], "occurrencesChanged": changed, "status": "text_replaced", "url": f"https://docs.google.com/document/d/{a['documentId']}/edit"}

DOC_ID = S("Document ID: the part of the docs.google.com/document/d/<ID>/ link", **ID)
DOCS_TOOLS = [
    Tool("read_doc", "Read a Google Doc's title and text (tables as rows with | between cells).", obj({"documentId": DOC_ID}, ["documentId"]), True, read_doc),
    Tool("append_text", "Add text at the end of a Google Doc (needs approval).", obj({"documentId": DOC_ID, "text": S("Text to add", maxLength=20000), "newParagraph": B("Start a new paragraph (default true)")}, ["documentId", "text"]), False, append_text),
    Tool("replace_text", "Replace every occurrence of some text in a Google Doc (needs approval).",
         obj({"documentId": DOC_ID, "find": S("Text to find", maxLength=1000), "replace": S("Replacement text", maxLength=5000), "matchCase": B("Match case")}, ["documentId", "find", "replace"]), False, replace_text),
]


# ---------- Sheets ----------
async def get_spreadsheet(http, a):
    data = await http.get(f"{SHEETS}/{seg(a['spreadsheetId'], 'spreadsheetId')}", fields="spreadsheetId,properties.title,sheets.properties(sheetId,title,index,gridProperties)")
    return {"spreadsheetId": data.get("spreadsheetId"), "title": (data.get("properties") or {}).get("title"),
            "sheets": [{"sheetId": s["properties"].get("sheetId"), "title": s["properties"].get("title"), "rows": (s["properties"].get("gridProperties") or {}).get("rowCount"),
                        "columns": (s["properties"].get("gridProperties") or {}).get("columnCount")} for s in data.get("sheets") or [] if "properties" in s],
            "url": f"https://docs.google.com/spreadsheets/d/{data.get('spreadsheetId')}/edit"}
async def get_values(http, a):
    data = await http.get(f"{SHEETS}/{seg(a['spreadsheetId'], 'spreadsheetId')}/values/{quote(a['range'], safe='')}", valueRenderOption="FORMATTED_VALUE")
    values = data.get("values") or []
    return {"range": data.get("range"), "values": values[:500], "rows": len(values), "truncated": len(values) > 500}
async def update_values(http, a):
    data = await http.put(f"{SHEETS}/{seg(a['spreadsheetId'], 'spreadsheetId')}/values/{quote(a['range'], safe='')}", {"range": a["range"], "values": a["values"]}, valueInputOption=a.get("valueInputOption", "USER_ENTERED"))
    return {"updatedRange": data.get("updatedRange"), "updatedCells": data.get("updatedCells"), "status": "values_updated", "url": f"https://docs.google.com/spreadsheets/d/{a['spreadsheetId']}/edit"}
async def append_values(http, a):
    data = await http.post(f"{SHEETS}/{seg(a['spreadsheetId'], 'spreadsheetId')}/values/{quote(a['range'], safe='')}:append", {"values": a["values"]}, valueInputOption=a.get("valueInputOption", "USER_ENTERED"), insertDataOption="INSERT_ROWS")
    return {"updatedRange": (data.get("updates") or {}).get("updatedRange"), "updatedCells": (data.get("updates") or {}).get("updatedCells"), "status": "rows_appended", "url": f"https://docs.google.com/spreadsheets/d/{a['spreadsheetId']}/edit"}

SHEET_ID = S("Spreadsheet ID: the part of the docs.google.com/spreadsheets/d/<ID>/ link", **ID)
RANGE = S("A1 range such as Sheet1!A1:C10", maxLength=200)
VALUES = A(A({"type": ["string", "number", "boolean"]}, "One row", 100), "Rows of cell values", 500)
INPUT = S("USER_ENTERED (parse like typing) or RAW", enum=["USER_ENTERED", "RAW"])
SHEETS_TOOLS = [
    Tool("get_spreadsheet", "A spreadsheet's title and its sheets with their sizes.", obj({"spreadsheetId": SHEET_ID}, ["spreadsheetId"]), True, get_spreadsheet),
    Tool("get_values", "Read cell values from a range.", obj({"spreadsheetId": SHEET_ID, "range": RANGE}, ["spreadsheetId", "range"]), True, get_values),
    Tool("update_values", "Write cell values into a range (needs approval).", obj({"spreadsheetId": SHEET_ID, "range": RANGE, "values": VALUES, "valueInputOption": INPUT}, ["spreadsheetId", "range", "values"]), False, update_values),
    Tool("append_values", "Add rows after the last row of a table (needs approval).", obj({"spreadsheetId": SHEET_ID, "range": RANGE, "values": VALUES, "valueInputOption": INPUT}, ["spreadsheetId", "range", "values"]), False, append_values),
]


# ---------- Chat ----------
def _space(s): return {"conversationId": s.get("name"), "displayName": s.get("displayName") or ("Direct message" if s.get("spaceType") == "DIRECT_MESSAGE" else s.get("name")),
                       "conversationType": s.get("spaceType"), "lastActiveTimestamp": s.get("lastActiveTime")}
def _chat_message(m):
    sender = m.get("sender") or {}
    return {"messageId": m.get("name"), "threadId": (m.get("thread") or {}).get("name"), "sender": {"displayName": sender.get("displayName") or "", "email": "", "type": sender.get("type")},
            "plaintextBody": (m.get("text") or m.get("formattedText") or "")[:MAX_TEXT], "createTime": m.get("createTime"), "spaceName": m.get("space", {}).get("name") if isinstance(m.get("space"), dict) else None}
async def _spaces(http, pages=3):
    spaces, token = [], None
    for _ in range(pages):
        data = await http.get(f"{CHAT}/spaces", pageSize=100, pageToken=token)
        spaces += data.get("spaces") or []; token = data.get("nextPageToken")
        if not token: break
    return spaces
async def search_conversations(http, a):
    query = (a.get("spaceNameQuery") or "").strip().lower()
    rows = [s for s in await _spaces(http) if not query or query in (s.get("displayName") or "").lower()]
    rows.sort(key=lambda s: s.get("lastActiveTime") or "", reverse=True)
    return {"conversations": [_space(s) for s in rows[: a.get("pageSize", 20)]]}
async def list_messages(http, a):
    flt = f'thread.name = "{space_name(a["threadId"], "threadId", THREAD_NAME)}"' if a.get("threadId") else None
    data = await http.get(f"{CHAT}/{space_name(a['conversationId'], 'conversationId')}/messages", pageSize=a.get("pageSize", 20), pageToken=a.get("pageToken"), orderBy="createTime desc", filter=flt)
    return {"messages": [_chat_message(m) for m in data.get("messages") or []], "nextPageToken": data.get("nextPageToken")}
async def search_messages(http, a):
    """The Chat REST API has no text search, so this scans recent messages in the most recently active spaces."""
    keywords = [k.lower() for k in ((a.get("searchParameters") or {}).get("keywords") or []) if isinstance(k, str) and k.strip()]
    spaces = sorted(await _spaces(http, 1), key=lambda s: s.get("lastActiveTime") or "", reverse=True)[:8]
    async def scan(space):
        try: data = await http.get(f"{CHAT}/{space_name(space['name'], 'space')}/messages", pageSize=50, orderBy="createTime desc")
        except GoogleRefused: return []
        return [{**_chat_message(m), "spaceName": space["name"], "spaceDisplayName": space.get("displayName")} for m in data.get("messages") or [] if all(k in (m.get("text") or "").lower() for k in keywords)]
    found = [m for chunk in await asyncio.gather(*(scan(s) for s in spaces)) for m in chunk]
    found.sort(key=lambda m: m.get("createTime") or "", reverse=True)
    return {"messages": found[: a.get("pageSize", 20)], "searchedSpaces": len(spaces), "note": "Searched the 50 most recent messages in the 8 most recently active spaces."}
async def send_message(http, a):
    body = {"text": a["messageText"]}
    params = {}
    if a.get("threadId"): body["thread"] = {"name": space_name(a["threadId"], "threadId", THREAD_NAME)}; params["messageReplyOption"] = "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
    message = await http.post(f"{CHAT}/{space_name(a['conversationId'], 'conversationId')}/messages", body, **params)
    return {"messageId": message.get("name"), "threadId": (message.get("thread") or {}).get("name"), "status": "sent"}

SPACE = S("Space name such as spaces/AAAA1234", pattern=r"^spaces/[A-Za-z0-9_-]+$")
CHAT_TOOLS = [
    Tool("search_conversations", "List the user's Chat spaces and direct messages, most recently active first, optionally filtered by name.",
         obj({"spaceNameQuery": S("Part of the space name"), "participants": A(S("Email"), "Not supported by the REST API; ignored", 5), "pageSize": I("Spaces to return", 1, 50)}), True, search_conversations),
    Tool("list_messages", "Recent messages in a Chat space, newest first.", obj({"conversationId": SPACE, "threadId": S("Thread name to filter on", **ID), "pageSize": I("Messages to return", 1, 50), "pageToken": S("Page token")}, ["conversationId"]), True, list_messages),
    Tool("search_messages", "Find recent Chat messages that contain all the keywords.", obj({"searchParameters": obj({"keywords": A(S("Keyword"), "Keywords", 5)}), "pageSize": I("Messages to return", 1, 50)}), True, search_messages),
    Tool("send_message", "Send a Chat message to a space or thread (needs approval).", obj({"conversationId": SPACE, "messageText": S("Message text", maxLength=4000), "threadId": S("Thread name to reply in", **ID)}, ["conversationId", "messageText"]), False, send_message),
]

# ---------- Drive ----------
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FILE_FIELDS = "id,name,mimeType,modifiedTime,size,parents,webViewLink,shared,trashed,owners(displayName,emailAddress),lastModifyingUser(displayName)"
FOLDER = "application/vnd.google-apps.folder"
EXPORTS = {"application/vnd.google-apps.document": "text/plain", "application/vnd.google-apps.spreadsheet": "text/csv",
           "application/vnd.google-apps.presentation": "text/plain", "application/vnd.google-apps.drawing": None}
TEXT_TYPES = ("text/", "application/json", "application/xml", "application/x-yaml", "application/javascript")
KINDS = {FOLDER: "Folder", "application/vnd.google-apps.document": "Google Doc", "application/vnd.google-apps.spreadsheet": "Google Sheet",
         "application/vnd.google-apps.presentation": "Google Slides", "application/vnd.google-apps.form": "Google Form", "application/pdf": "PDF"}
MAX_DOWNLOAD = 1_000_000
ALL = {"supportsAllDrives": "true"}


def _quote(value): return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"
def _file(f):
    owners = f.get("owners") or []
    return {"fileId": f.get("id"), "name": f.get("name", ""), "mimeType": f.get("mimeType", ""), "kind": KINDS.get(f.get("mimeType", ""), "File"),
            "modifiedTime": f.get("modifiedTime"), "size": int(f["size"]) if str(f.get("size", "")).isdigit() else None, "parents": f.get("parents") or [],
            "url": f.get("webViewLink"), "shared": bool(f.get("shared")), "trashed": bool(f.get("trashed")),
            "owner": (owners[0].get("displayName") or owners[0].get("emailAddress")) if owners else None}
def drive_query(a):
    """Orbit builds the Drive query from typed fields (quotes escaped) so a model can't inject query syntax."""
    parts = [] if a.get("includeTrashed") else ["trashed = false"]
    if a.get("text"): parts.append(f"fullText contains {_quote(a['text'])}")
    if a.get("name"): parts.append(f"name contains {_quote(a['name'])}")
    if a.get("folderId"): parts.append(f"{_quote(a['folderId'])} in parents")
    if a.get("mimeType"): parts.append(f"mimeType = {_quote(a['mimeType'])}")
    if a.get("foldersOnly"): parts.append(f"mimeType = {_quote(FOLDER)}")
    if a.get("modifiedAfter"): parts.append(f"modifiedTime > {_quote(a['modifiedAfter'])}")
    if a.get("sharedWithMe"): parts.append("sharedWithMe = true")
    return " and ".join(parts)
async def _list(http, query, a, order):
    data = await http.get(f"{DRIVE}/files", q=query, pageSize=a.get("pageSize", 25), pageToken=a.get("pageToken"), orderBy=order,
                          fields=f"nextPageToken,files({FILE_FIELDS})", includeItemsFromAllDrives="true", **ALL)
    return {"files": [_file(f) for f in data.get("files") or []], "nextPageToken": data.get("nextPageToken")}
async def search_files(http, a): return await _list(http, drive_query(a), a, None if a.get("text") else (a.get("orderBy") or "modifiedTime desc"))
async def list_folder(http, a):
    return {**await _list(http, drive_query({**a, "folderId": a.get("folderId") or "root"}), a, "folder,name"), "folderId": a.get("folderId") or "root"}
async def get_file(http, a): return _file(await http.get(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", fields=FILE_FIELDS, **ALL))
async def read_file(http, a):
    meta = await get_file(http, a)
    mime, url = meta["mimeType"], f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}"
    if mime in EXPORTS:
        if EXPORTS[mime] is None: return {**meta, "text": "", "readable": False, "note": "This kind of Google file can't be exported as text."}
        response = await http.send("GET", f"{url}/export", params={"mimeType": EXPORTS[mime]})
    elif mime.startswith(TEXT_TYPES) or mime == "text/csv":
        if (meta["size"] or 0) > MAX_DOWNLOAD * 5: return {**meta, "text": "", "readable": False, "note": "This file is too large to read here."}
        response = await http.send("GET", url, params={"alt": "media", **ALL})
    else: return {**meta, "text": "", "readable": False, "note": f"A {meta['kind'].lower()} ({mime}) can't be read as text. Open it in Google Drive."}
    if response.status_code >= 300: raise GoogleRefused(response)
    body = response.content[:MAX_DOWNLOAD].decode("utf-8", "replace")
    return {**meta, "text": body[:MAX_TEXT], "readable": True, "truncated": len(response.content) > MAX_DOWNLOAD or len(body) > MAX_TEXT}
async def preview_file(http, a):
    """Only the file's details: the preview card fetches the content itself (files.py). The model never gets the bytes or text."""
    return {**await get_file(http, a), "previewable": True}
async def list_permissions(http, a):
    data = await http.get(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}/permissions", fields="permissions(id,type,role,emailAddress,displayName,domain)", **ALL)
    return {"fileId": a["fileId"], "permissions": [{k: p.get(k) for k in ("id", "type", "role", "emailAddress", "displayName", "domain")} for p in data.get("permissions") or []]}
async def create_folder(http, a):
    body = {"name": a["name"], "mimeType": FOLDER, **({"parents": [a["parentId"]]} if a.get("parentId") else {})}
    return {**_file(await http.post(f"{DRIVE}/files", body, fields=FILE_FIELDS, **ALL)), "status": "folder_created"}
async def create_file(http, a):
    meta = {"name": a["name"], **({"parents": [a["parentId"]]} if a.get("parentId") else {})}
    source = a.get("mimeType") or "text/plain"
    if a.get("asGoogleDoc"): meta["mimeType"] = "application/vnd.google-apps.document"; source = "text/plain"
    boundary = "orbit-drive-upload"
    payload = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
               f"--{boundary}\r\nContent-Type: {source}; charset=UTF-8\r\n\r\n{a.get('content', '')}\r\n--{boundary}--").encode()
    response = await http.send("POST", UPLOAD, params={"uploadType": "multipart", "fields": FILE_FIELDS, **ALL}, content=payload,
                                      headers={"Content-Type": f"multipart/related; boundary={boundary}"})
    if response.status_code >= 300: raise GoogleRefused(response)
    return {**_file(response.json()), "status": "file_created"}
async def update_file_content(http, a):
    meta = await get_file(http, a)
    if meta["mimeType"].startswith("application/vnd.google-apps"): return {"fileId": a["fileId"], "status": "unsupported", "note": "Google Docs, Sheets and Slides are edited with the docs and sheets tools."}
    response = await http.send("PATCH", f"{UPLOAD}/{seg(a['fileId'], 'fileId')}", params={"uploadType": "media", "fields": FILE_FIELDS, **ALL},
                                       content=a["content"].encode(), headers={"Content-Type": meta["mimeType"] or "text/plain"})
    if response.status_code >= 300: raise GoogleRefused(response)
    return {**_file(response.json()), "status": "content_replaced"}
async def rename_file(http, a): return {**_file(await http.patch(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", {"name": a["name"]}, fields=FILE_FIELDS, **ALL)), "status": "renamed"}
async def move_file(http, a):
    current = await http.get(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", fields="parents", **ALL)
    moved = await http.patch(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", {}, addParents=a["newParentId"], removeParents=",".join(current.get("parents") or []) or None, fields=FILE_FIELDS, **ALL)
    return {**_file(moved), "status": "moved"}
async def copy_file(http, a):
    body = {k: v for k, v in (("name", a.get("name")), ("parents", [a["parentId"]] if a.get("parentId") else None)) if v}
    return {**_file(await http.post(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}/copy", body, fields=FILE_FIELDS, **ALL)), "status": "copied"}
async def trash_file(http, a): return {**_file(await http.patch(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", {"trashed": True}, fields=FILE_FIELDS, **ALL)), "status": "trashed"}
async def restore_file(http, a): return {**_file(await http.patch(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}", {"trashed": False}, fields=FILE_FIELDS, **ALL)), "status": "restored"}
async def share_file(http, a):
    permission = await http.post(f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}/permissions", {"type": "user", "role": a["role"], "emailAddress": a["emailAddress"]},
                                 sendNotificationEmail="true" if a.get("notify", True) else "false", emailMessage=a.get("message") if a.get("notify", True) else None,
                                 fields="id,type,role,emailAddress", **ALL)
    return {"fileId": a["fileId"], "permission": permission, "status": "shared"}
async def unshare_file(http, a):
    await http.request("DELETE", f"{DRIVE}/files/{seg(a['fileId'], 'fileId')}/permissions/{seg(a['permissionId'], 'permissionId')}", params=ALL)
    return {"fileId": a["fileId"], "permissionId": a["permissionId"], "status": "unshared"}

FILE_ID = S("Drive file or folder ID (the part of its drive.google.com or docs.google.com link)", **ID)
FOLDER_ID = S("Folder ID; root (My Drive) when omitted", **ID)
TEXT_MIME = S("Content type of a new file", enum=["text/plain", "text/markdown", "text/csv", "application/json", "text/html"])
SEARCH = {"text": S("Words to find in file names and contents", maxLength=200), "name": S("Part of the file name", maxLength=200), "folderId": FOLDER_ID,
          "mimeType": S("Exact MIME type, e.g. application/vnd.google-apps.document or application/pdf", maxLength=120), "foldersOnly": B("Only folders"),
          "modifiedAfter": S("Only files changed after this " + TIME), "sharedWithMe": B("Only files others shared with the user"), "includeTrashed": B("Include files in the trash"),
          "orderBy": S("Sort order", enum=["modifiedTime desc", "name", "createdTime desc", "folder,name"]), "pageSize": I("Files to return", 1, 50), "pageToken": S("Page token")}
DRIVE_TOOLS = [
    Tool("search_files", "Search Google Drive by words in names or contents, name, folder, type or date. Returns file IDs, names, types, owners, dates and links.", obj(SEARCH), True, search_files),
    Tool("list_folder", "List what is in a Drive folder (My Drive when folderId is omitted), folders first.", obj({"folderId": FOLDER_ID, "pageSize": I("Items to return", 1, 50), "pageToken": S("Page token")}), True, list_folder),
    Tool("get_file", "Details of one Drive file or folder: name, type, owner, size, dates, link and whether it is shared.", obj({"fileId": FILE_ID}, ["fileId"]), True, get_file),
    Tool("read_file", "Read a Drive file's text: Google Docs and Slides as text, Google Sheets as CSV, and text, CSV, JSON or Markdown files. Other types return their details only.", obj({"fileId": FILE_ID}, ["fileId"]), True, read_file),
    Tool("preview_file", "Show a Drive file on a preview card: images, PDFs, Google Docs, Sheets and Slides, Word, PowerPoint and Excel files, Markdown, HTML, text and CSV. You get only the file's name, type and size, never its content; use read_file when you need the text.", obj({"fileId": FILE_ID}, ["fileId"]), True, preview_file),
    Tool("list_permissions", "Who a Drive file or folder is shared with, and their roles.", obj({"fileId": FILE_ID}, ["fileId"]), True, list_permissions),
    Tool("create_folder", "Create a Drive folder (needs approval).", obj({"name": S("Folder name", maxLength=200), "parentId": FOLDER_ID}, ["name"]), False, create_folder),
    Tool("create_file", "Create a Drive file from text, or a Google Doc with asGoogleDoc (needs approval).",
         obj({"name": S("File name", maxLength=200), "content": S("File contents", maxLength=100000), "mimeType": TEXT_MIME, "asGoogleDoc": B("Create a Google Doc from the text"), "parentId": FOLDER_ID}, ["name", "content"]), False, create_file),
    Tool("update_file_content", "Replace the whole content of a text file in Drive (needs approval). Google Docs and Sheets use the docs and sheets tools.", obj({"fileId": FILE_ID, "content": S("New contents", maxLength=100000)}, ["fileId", "content"]), False, update_file_content),
    Tool("rename_file", "Rename a Drive file or folder (needs approval).", obj({"fileId": FILE_ID, "name": S("New name", maxLength=200)}, ["fileId", "name"]), False, rename_file),
    Tool("move_file", "Move a Drive file or folder into another folder (needs approval).", obj({"fileId": FILE_ID, "newParentId": S("Destination folder ID, or root", **ID)}, ["fileId", "newParentId"]), False, move_file),
    Tool("copy_file", "Copy a Drive file (needs approval).", obj({"fileId": FILE_ID, "name": S("Name of the copy", maxLength=200), "parentId": FOLDER_ID}, ["fileId"]), False, copy_file),
    Tool("trash_file", "Move a Drive file or folder to the trash, where it can be restored for 30 days (needs approval). Orbit never deletes permanently.", obj({"fileId": FILE_ID}, ["fileId"]), False, trash_file),
    Tool("restore_file", "Take a Drive file or folder out of the trash (needs approval).", obj({"fileId": FILE_ID}, ["fileId"]), False, restore_file),
    Tool("share_file", "Share a Drive file or folder with one person by email (needs approval). Public or anyone-with-the-link sharing is not available.",
         obj({"fileId": FILE_ID, "emailAddress": S("The person's email address", maxLength=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"), "role": S("Access to give", enum=["reader", "commenter", "writer"]),
              "notify": B("Email them about it (default true)"), "message": S("Message in the notification email", maxLength=1000)}, ["fileId", "emailAddress", "role"]), False, share_file),
    Tool("unshare_file", "Remove one person's access to a Drive file or folder (needs approval). Get the permissionId from list_permissions.", obj({"fileId": FILE_ID, "permissionId": S("Permission ID", **ID)}, ["fileId", "permissionId"]), False, unshare_file),
]


async def describe_drive_target(uid, connection_id, arguments):
    """Names the Drive file a write would touch, for the review card ("Trash 'Budget.xlsx'" rather than a bare ID)."""
    found = {}
    token = await auth.access_token(uid, connection_id)
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(10), follow_redirects=False) as client:
        http = Http(client)
        for key in ("fileId", "parentId", "newParentId"):
            value = arguments.get(key)
            if not isinstance(value, str) or not value: continue
            if value == "root": found[key] = {"name": "My Drive", "kind": "Folder"}; continue
            try: meta = _file(await http.get(f"{DRIVE}/files/{seg(value, key)}", fields="id,name,mimeType,owners(displayName,emailAddress),shared", **ALL))
            except (GoogleRefused, WorkspaceError, httpx.HTTPError): found[key] = {"name": "(not found)", "kind": "Unknown"}; continue
            found[key] = {"name": meta["name"], "kind": meta["kind"], "owner": meta["owner"], "shared": meta["shared"]}
    return found


TOOLS = {"gmail": GMAIL_TOOLS, "calendar": CALENDAR_TOOLS, "docs": DOCS_TOOLS, "sheets": SHEETS_TOOLS, "chat": CHAT_TOOLS, "drive": DRIVE_TOOLS}


# ---------- transport entry points ----------
def catalog(service): return list(TOOLS.get(service, []))
async def call(uid, connection_id, service, name, arguments):
    tool = next((t for t in TOOLS.get(service, []) if t.name == name), None)
    if tool is None: return Result(f"Orbit has no {service} tool named {name}.", True)
    token = await auth.access_token(uid, connection_id)
    try:
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(25, read=60), follow_redirects=False) as client:
            return Result(await tool.handler(Http(client), dict(arguments or {})))
    except GoogleRefused as error: return Result(error.message, True)
    except WorkspaceError: raise
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
        raise WorkspaceError("google_unavailable", f"Google didn't answer the {name} request. No success was confirmed.", 503) from error
