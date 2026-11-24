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
    async def request(self, method, url, **kwargs):
        response = await self.client.request(method, url, **kwargs)
        if response.status_code == 401: raise WorkspaceError("reconnect_required", "Google needs this account to be reconnected.", 401)
        if response.status_code == 429: raise limiter.rate_limited(WorkspaceError, "Google is rate limiting requests. Wait before trying again.", limiter.wait_hint(response.headers))
        if response.status_code >= 400: raise GoogleRefused(response)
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
    if part.get("filename"): out["attachments"].append({"filename": part["filename"][:200]})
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
        data = await http.request("GET", f"{GMAIL}/threads/{quote(item['id'])}", params=[("format", "metadata")] + [("metadataHeaders", h) for h in METADATA])
        return {"id": data.get("id"), "messages": [_message(m) for m in data.get("messages") or []]}
    threads = await asyncio.gather(*(one(item) for item in (listing.get("threads") or [])[:25]))
    return {"threads": threads, "nextPageToken": listing.get("nextPageToken"), "resultCountEstimate": listing.get("resultSizeEstimate")}
async def get_thread(http, a):
    full = a.get("messageFormat", "FULL_CONTENT") != "MINIMAL"
    data = await http.get(f"{GMAIL}/threads/{quote(a['threadId'])}", format="full" if full else "metadata")
    return {"id": data.get("id"), "messages": [_message(m, full) for m in data.get("messages") or []]}
async def get_message(http, a): return _message(await http.get(f"{GMAIL}/messages/{quote(a['messageId'])}", format="full"), True)
async def list_labels(http, a):
    data = await http.get(f"{GMAIL}/labels")
    return {"labels": [{"id": l.get("id"), "name": l.get("name"), "type": l.get("type")} for l in data.get("labels") or []]}
async def list_drafts(http, a):
    data = await http.get(f"{GMAIL}/drafts", maxResults=a.get("pageSize", 10), pageToken=a.get("pageToken"))
    async def one(item):
        draft = await http.request("GET", f"{GMAIL}/drafts/{quote(item['id'])}", params=[("format", "metadata")] + [("metadataHeaders", h) for h in METADATA])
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
        original = await http.request("GET", f"{GMAIL}/messages/{quote(a['replyToMessageId'])}", params=[("format", "metadata"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References")])
        head = _headers(original)
        if head.get("message-id"):
            email["In-Reply-To"] = head["message-id"]
            email["References"] = (head.get("references", "") + " " + head["message-id"]).strip()
        message["threadId"] = original.get("threadId")
    message["raw"] = base64.urlsafe_b64encode(email.as_bytes()).decode()
    draft = await http.post(f"{GMAIL}/drafts", {"message": message})
    return {"draftId": draft.get("id"), "messageId": (draft.get("message") or {}).get("id"), "threadId": (draft.get("message") or {}).get("threadId"), "status": "draft_created"}
async def modify_labels(http, a):
    data = await http.post(f"{GMAIL}/threads/{quote(a['threadId'])}/modify", {"addLabelIds": a.get("addLabelIds") or [], "removeLabelIds": a.get("removeLabelIds") or []})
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
def _calendar(a): return quote(a.get("calendarId") or "primary", safe="@.")
async def list_calendars(http, a):
    data = await http.get(f"{CALENDAR}/users/me/calendarList", maxResults=a.get("pageSize", 50), pageToken=a.get("pageToken"))
    return {"calendars": [{"calendarId": c.get("id"), "summary": c.get("summary"), "primary": bool(c.get("primary")), "timeZone": c.get("timeZone"), "accessRole": c.get("accessRole")} for c in data.get("items") or []], "nextPageToken": data.get("nextPageToken")}
async def list_events(http, a):
    data = await http.get(f"{CALENDAR}/calendars/{_calendar(a)}/events", timeMin=a.get("startTime"), timeMax=a.get("endTime"), q=a.get("fullText"), timeZone=a.get("timeZone"),
                          maxResults=a.get("pageSize", 25), pageToken=a.get("pageToken"), singleEvents="true", orderBy="startTime")
    return {"events": [_event(e) for e in data.get("items") or []], "timeZone": data.get("timeZone"), "nextPageToken": data.get("nextPageToken")}
async def get_event(http, a): return _event(await http.get(f"{CALENDAR}/calendars/{_calendar(a)}/events/{quote(a['eventId'])}"))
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
    return {**_event(await http.patch(f"{CALENDAR}/calendars/{_calendar(a)}/events/{quote(a['eventId'])}", _event_body(a), sendUpdates=a.get("sendUpdates", "none"))), "status_change": "updated"}
async def delete_event(http, a):
    await http.request("DELETE", f"{CALENDAR}/calendars/{_calendar(a)}/events/{quote(a['eventId'])}", params={"sendUpdates": a.get("sendUpdates", "none")})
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
    document = await http.get(f"{DOCS}/{quote(a['documentId'])}")
    text, clipped = _doc_text(document)
    return {"documentId": document.get("documentId"), "title": document.get("title", ""), "revisionId": document.get("revisionId"), "text": text, "truncated": clipped,
            "url": f"https://docs.google.com/document/d/{document.get('documentId')}/edit"}
async def append_text(http, a):
    await http.post(f"{DOCS}/{quote(a['documentId'])}:batchUpdate", {"requests": [{"insertText": {"endOfSegmentLocation": {}, "text": ("\n" if a.get("newParagraph", True) else "") + a["text"]}}]})
    return {"documentId": a["documentId"], "status": "text_appended"}
async def replace_text(http, a):
    data = await http.post(f"{DOCS}/{quote(a['documentId'])}:batchUpdate", {"requests": [{"replaceAllText": {"containsText": {"text": a["find"], "matchCase": bool(a.get("matchCase"))}, "replaceText": a["replace"]}}]})
    changed = ((data.get("replies") or [{}])[0].get("replaceAllText") or {}).get("occurrencesChanged", 0)
    return {"documentId": a["documentId"], "occurrencesChanged": changed, "status": "text_replaced"}

DOC_ID = S("Document ID: the part of the docs.google.com/document/d/<ID>/ link", **ID)
DOCS_TOOLS = [
    Tool("read_doc", "Read a Google Doc's title and text (tables as rows with | between cells).", obj({"documentId": DOC_ID}, ["documentId"]), True, read_doc),
    Tool("append_text", "Add text at the end of a Google Doc (needs approval).", obj({"documentId": DOC_ID, "text": S("Text to add", maxLength=20000), "newParagraph": B("Start a new paragraph (default true)")}, ["documentId", "text"]), False, append_text),
    Tool("replace_text", "Replace every occurrence of some text in a Google Doc (needs approval).",
         obj({"documentId": DOC_ID, "find": S("Text to find", maxLength=1000), "replace": S("Replacement text", maxLength=5000), "matchCase": B("Match case")}, ["documentId", "find", "replace"]), False, replace_text),
]


# ---------- Sheets ----------
async def get_spreadsheet(http, a):
    data = await http.get(f"{SHEETS}/{quote(a['spreadsheetId'])}", fields="spreadsheetId,properties.title,sheets.properties(sheetId,title,index,gridProperties)")
    return {"spreadsheetId": data.get("spreadsheetId"), "title": (data.get("properties") or {}).get("title"),
            "sheets": [{"sheetId": s["properties"].get("sheetId"), "title": s["properties"].get("title"), "rows": (s["properties"].get("gridProperties") or {}).get("rowCount"),
                        "columns": (s["properties"].get("gridProperties") or {}).get("columnCount")} for s in data.get("sheets") or [] if "properties" in s],
            "url": f"https://docs.google.com/spreadsheets/d/{data.get('spreadsheetId')}/edit"}
async def get_values(http, a):
    data = await http.get(f"{SHEETS}/{quote(a['spreadsheetId'])}/values/{quote(a['range'], safe='')}", valueRenderOption="FORMATTED_VALUE")
    values = data.get("values") or []
    return {"range": data.get("range"), "values": values[:500], "rows": len(values), "truncated": len(values) > 500}
async def update_values(http, a):
    data = await http.put(f"{SHEETS}/{quote(a['spreadsheetId'])}/values/{quote(a['range'], safe='')}", {"range": a["range"], "values": a["values"]}, valueInputOption=a.get("valueInputOption", "USER_ENTERED"))
    return {"updatedRange": data.get("updatedRange"), "updatedCells": data.get("updatedCells"), "status": "values_updated"}
async def append_values(http, a):
    data = await http.post(f"{SHEETS}/{quote(a['spreadsheetId'])}/values/{quote(a['range'], safe='')}:append", {"values": a["values"]}, valueInputOption=a.get("valueInputOption", "USER_ENTERED"), insertDataOption="INSERT_ROWS")
    return {"updatedRange": (data.get("updates") or {}).get("updatedRange"), "updatedCells": (data.get("updates") or {}).get("updatedCells"), "status": "rows_appended"}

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
    flt = f'thread.name = "{a["threadId"]}"' if a.get("threadId") else None
    data = await http.get(f"{CHAT}/{a['conversationId']}/messages", pageSize=a.get("pageSize", 20), pageToken=a.get("pageToken"), orderBy="createTime desc", filter=flt)
    return {"messages": [_chat_message(m) for m in data.get("messages") or []], "nextPageToken": data.get("nextPageToken")}
async def search_messages(http, a):
    """The Chat REST API has no text search, so this scans recent messages in the most recently active spaces."""
    keywords = [k.lower() for k in ((a.get("searchParameters") or {}).get("keywords") or []) if isinstance(k, str) and k.strip()]
    spaces = sorted(await _spaces(http, 1), key=lambda s: s.get("lastActiveTime") or "", reverse=True)[:8]
    async def scan(space):
        try: data = await http.get(f"{CHAT}/{space['name']}/messages", pageSize=50, orderBy="createTime desc")
        except GoogleRefused: return []
        return [{**_chat_message(m), "spaceName": space["name"], "spaceDisplayName": space.get("displayName")} for m in data.get("messages") or [] if all(k in (m.get("text") or "").lower() for k in keywords)]
    found = [m for chunk in await asyncio.gather(*(scan(s) for s in spaces)) for m in chunk]
    found.sort(key=lambda m: m.get("createTime") or "", reverse=True)
    return {"messages": found[: a.get("pageSize", 20)], "searchedSpaces": len(spaces), "note": "Searched the 50 most recent messages in the 8 most recently active spaces."}
async def send_message(http, a):
    body = {"text": a["messageText"]}
    params = {}
    if a.get("threadId"): body["thread"] = {"name": a["threadId"]}; params["messageReplyOption"] = "REPLY_MESSAGE_FALLBACK_TO_NEW_THREAD"
    message = await http.post(f"{CHAT}/{a['conversationId']}/messages", body, **params)
    return {"messageId": message.get("name"), "threadId": (message.get("thread") or {}).get("name"), "status": "sent"}

SPACE = S("Space name such as spaces/AAAA1234", pattern=r"^spaces/[A-Za-z0-9_-]+$")
CHAT_TOOLS = [
    Tool("search_conversations", "List the user's Chat spaces and direct messages, most recently active first, optionally filtered by name.",
         obj({"spaceNameQuery": S("Part of the space name"), "participants": A(S("Email"), "Not supported by the REST API; ignored", 5), "pageSize": I("Spaces to return", 1, 50)}), True, search_conversations),
    Tool("list_messages", "Recent messages in a Chat space, newest first.", obj({"conversationId": SPACE, "threadId": S("Thread name to filter on", **ID), "pageSize": I("Messages to return", 1, 50), "pageToken": S("Page token")}, ["conversationId"]), True, list_messages),
    Tool("search_messages", "Find recent Chat messages that contain all the keywords.", obj({"searchParameters": obj({"keywords": A(S("Keyword"), "Keywords", 5)}), "pageSize": I("Messages to return", 1, 50)}), True, search_messages),
    Tool("send_message", "Send a Chat message to a space or thread (needs approval).", obj({"conversationId": SPACE, "messageText": S("Message text", maxLength=4000), "threadId": S("Thread name to reply in", **ID)}, ["conversationId", "messageText"]), False, send_message),
]

TOOLS = {"gmail": GMAIL_TOOLS, "calendar": CALENDAR_TOOLS, "docs": DOCS_TOOLS, "sheets": SHEETS_TOOLS, "chat": CHAT_TOOLS}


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
