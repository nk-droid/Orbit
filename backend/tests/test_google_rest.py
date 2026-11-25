"""The Google Workspace REST adapter (orbit/workspace/rest.py) against a fake Google HTTP API: catalog safety, result shapes
the gateway and intents depend on, and error mapping. Live behaviour was checked against real accounts on 24 Nov 2026."""
import asyncio
import base64
import json
import httpx
import pytest
from orbit.workspace import config, intents, rest, transport
from orbit.workspace.config import WorkspaceError

UID, CID = "alice", "conn-1"


def b64(text): return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FakeGoogle:
    def __init__(self): self.requests, self.routes = [], {}
    def route(self, method, path, response, status=200): self.routes[(method, path)] = (status, response)
    def handler(self, request: httpx.Request):
        self.requests.append(request)
        status, body = self.routes.get((request.method, request.url.path), (404, {"error": {"message": "Not found"}}))
        return httpx.Response(status, json=body(request) if callable(body) else body)


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    real = httpx.AsyncClient
    monkeypatch.setattr(rest.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(fake.handler), **kw))
    async def token(uid, cid): return "test-access-token"
    monkeypatch.setattr(rest.auth, "access_token", token)
    monkeypatch.delenv("ORBIT_GOOGLE_TRANSPORT", raising=False)
    return fake


def call(service, name, args):
    return asyncio.run(transport.call(UID, CID, service, name, args, None)).model_dump()


def test_rest_is_the_default_and_mcp_is_opt_in(monkeypatch):
    monkeypatch.delenv("ORBIT_GOOGLE_TRANSPORT", raising=False)
    assert transport.mode() == "rest"
    monkeypatch.setenv("ORBIT_GOOGLE_TRANSPORT", "mcp")
    assert transport.mode() == "mcp"


def test_every_write_needs_review_and_every_read_is_listed():
    """A tool runs without review only if it is in readTools; every REST write must therefore be absent from it."""
    for service, tools in rest.TOOLS.items():
        reads = set(config.SERVICES[service]["readTools"])
        for tool in tools:
            assert (tool.name in reads) == tool.read, f"{service}.{tool.name}: read={tool.read} but readTools says {tool.name in reads}"
            assert tool.inputSchema["type"] == "object" and tool.inputSchema["additionalProperties"] is False
        assert any(not t.read for t in tools), f"{service} offers at least one reviewed write"


def test_intent_tools_exist_with_the_fields_the_intents_send():
    for name, spec in intents.INTENTS.items():
        if spec["class"] == "send": continue
        tool = next((t for t in rest.TOOLS[spec["service"]] if t.name == spec["tool"]), None)
        assert tool is not None, f"{name} needs {spec['service']}.{spec['tool']}"
        assert set(spec["args"]) <= set(tool.inputSchema["properties"]), f"{name} sends fields the REST tool doesn't accept"


def test_search_threads_returns_the_shape_mail_cards_read(google):
    google.route("GET", "/gmail/v1/users/me/threads", {"threads": [{"id": "t1"}], "resultSizeEstimate": 1})
    google.route("GET", "/gmail/v1/users/me/threads/t1", {"id": "t1", "messages": [{"id": "m1", "threadId": "t1", "snippet": "Hi", "labelIds": ["UNREAD", "INBOX"],
        "payload": {"headers": [{"name": "From", "value": "Ada <ada@example.com>"}, {"name": "Subject", "value": "Plan"}, {"name": "Date", "value": "Mon, 24 Nov 2026"}]}}]})
    value = call("gmail", "search_threads", {"query": "is:unread", "pageSize": 3})
    assert not value["isError"]
    card = intents.threads(value["structuredContent"])
    assert card["threads"][0] == {"threadId": "t1", "messageId": "m1", "from": {"name": "Ada", "email": "ada@example.com"}, "subject": "Plan", "snippet": "Hi",
                                  "date": "Mon, 24 Nov 2026", "unread": True, "messages": 1}
    assert google.requests[0].url.params["q"] == "is:unread" and google.requests[0].headers["authorization"] == "Bearer test-access-token"


def test_get_thread_decodes_plain_html_and_attachments(google):
    google.route("GET", "/gmail/v1/users/me/threads/t1", {"id": "t1", "messages": [{"id": "m1", "payload": {"headers": [{"name": "To", "value": "a@x.com, \"B, C\" <b@x.com>"}], "parts": [
        {"mimeType": "text/plain", "body": {"data": b64("Plain body")}}, {"mimeType": "text/html", "body": {"data": b64("<p>Html</p>")}}, {"mimeType": "application/pdf", "filename": "deck.pdf", "body": {}}]}}]})
    message = call("gmail", "get_thread", {"threadId": "t1"})["structuredContent"]["messages"][0]
    assert message["plaintextBody"] == "Plain body" and message["htmlBody"] == "<p>Html</p>" and message["attachments"] == [{"filename": "deck.pdf", "mimeType": "application/pdf", "size": None, "attachmentId": None, "partId": None}]
    assert message["toRecipients"] == ["a@x.com", "\"B, C\" <b@x.com>"]
    assert intents.thread({"id": "t1", "messages": [message]})["messages"][0]["text"] == "Plain body"


def test_create_draft_builds_a_reply_in_the_same_thread(google):
    google.route("GET", "/gmail/v1/users/me/messages/m1", {"id": "m1", "threadId": "t1", "payload": {"headers": [{"name": "Message-ID", "value": "<orig@x.com>"}]}})
    google.route("POST", "/gmail/v1/users/me/drafts", lambda r: {"id": "d1", "message": {"id": "m2", "threadId": json.loads(r.content)["message"]["threadId"]}})
    value = call("gmail", "create_draft", {"to": ["a@x.com"], "subject": "Re: Plan", "body": "Sounds good", "replyToMessageId": "m1"})["structuredContent"]
    assert value == {"draftId": "d1", "messageId": "m2", "threadId": "t1", "status": "draft_created"}
    raw = base64.urlsafe_b64decode(json.loads(google.requests[-1].content)["message"]["raw"] + "==").decode()
    assert "In-Reply-To: <orig@x.com>" in raw and "To: a@x.com" in raw


def test_calendar_expands_recurring_events_in_time_order(google):
    google.route("GET", "/calendar/v3/calendars/primary/events", {"items": [{"id": "e1", "summary": "Standup", "start": {"dateTime": "2026-11-25T09:00:00Z"}}], "timeZone": "Asia/Kolkata"})
    value = call("calendar", "list_events", {"startTime": "2026-11-25T00:00:00Z", "endTime": "2026-11-26T00:00:00Z"})["structuredContent"]
    assert value["events"][0]["summary"] == "Standup"
    params = google.requests[0].url.params
    assert params["singleEvents"] == "true" and params["orderBy"] == "startTime" and params["timeMin"] == "2026-11-25T00:00:00Z"


def test_docs_text_includes_tables(google):
    google.route("GET", "/v1/documents/doc1", {"documentId": "doc1", "title": "Notes", "body": {"content": [
        {"paragraph": {"elements": [{"textRun": {"content": "Hello\n"}}]}},
        {"table": {"tableRows": [{"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "A\n"}}]}}]}, {"content": [{"paragraph": {"elements": [{"textRun": {"content": "B\n"}}]}}]}]}]}}]}})
    value = call("docs", "read_doc", {"documentId": "doc1"})["structuredContent"]
    assert value["title"] == "Notes" and value["text"] == "Hello\nA | B\n"


def test_chat_spaces_and_messages_use_the_intent_shapes(google):
    google.route("GET", "/v1/spaces", {"spaces": [{"name": "spaces/AAA", "displayName": "Team", "spaceType": "SPACE", "lastActiveTime": "2026-11-24T10:00:00Z"},
                                                   {"name": "spaces/BBB", "displayName": "Other", "spaceType": "SPACE", "lastActiveTime": "2026-11-20T10:00:00Z"}]})
    google.route("GET", "/v1/spaces/AAA/messages", {"messages": [{"name": "spaces/AAA/messages/1", "text": "Ship it", "createTime": "2026-11-24T10:00:00Z", "thread": {"name": "spaces/AAA/threads/T"}, "sender": {"displayName": "Ada"}}]})
    spaces = call("chat", "search_conversations", {"spaceNameQuery": "tea"})["structuredContent"]["conversations"]
    assert [s["conversationId"] for s in spaces] == ["spaces/AAA"]
    messages = intents.chat_messages(call("chat", "list_messages", {"conversationId": "spaces/AAA"})["structuredContent"])["messages"]
    assert messages[0]["sender"] == "Ada" and messages[0]["text"] == "Ship it" and messages[0]["threadId"] == "spaces/AAA/threads/T"


def test_google_refusals_become_tool_errors_with_googles_reason(google):
    google.route("GET", "/v1/spaces", {"error": {"message": "Google Chat app not found. To create a Chat app, you must turn on the Chat API."}}, 404)
    value = call("chat", "search_conversations", {})
    assert value["isError"] and "Chat app not found" in value["content"][0]["text"] and "test-access-token" not in json.dumps(value)


def test_expired_access_asks_for_a_reconnect(google):
    google.route("GET", "/gmail/v1/users/me/labels", {"error": {"message": "Invalid Credentials"}}, 401)
    with pytest.raises(WorkspaceError) as caught: call("gmail", "list_labels", {})
    assert caught.value.detail["code"] == "reconnect_required"


# ---------- display views (views.py) ----------
from orbit.workspace import views


def test_views_turn_reads_into_cards_instead_of_raw_json():
    mail = views.build(UID, CID, "gmail", "search_threads", {"threads": [{"id": "t1", "messages": [{"id": "m1", "sender": "Ada <ada@example.com>", "subject": "Plan", "labelIds": ["UNREAD"]}]}]})
    assert mail["kind"] == "mail_list" and mail["threads"][0]["subject"] == "Plan"
    events = views.build(UID, CID, "calendar", "list_events", {"events": [{"summary": "Standup", "start": {"dateTime": "2026-11-25T09:00:00+05:30"}, "end": {"dateTime": "2026-11-25T09:30:00+05:30"},
                                                                           "location": "Room 4", "htmlLink": "https://www.google.com/calendar/event?eid=x"}]})
    assert events == {"kind": "rows", "title": "Events", "truncated": False, "rows": [{"title": "Standup", "detail": "Wed 25 Nov, 09:00–09:30", "meta": "Room 4", "url": "https://www.google.com/calendar/event?eid=x"}]}
    doc = views.build(UID, CID, "docs", "read_doc", {"title": "Notes", "text": "Hello", "url": "https://docs.google.com/document/d/x/edit"})
    assert doc == {"kind": "text", "title": "Notes", "text": "Hello", "url": "https://docs.google.com/document/d/x/edit", "linkLabel": "Open in Google Docs", "truncated": False}
    cells = views.build(UID, CID, "sheets", "get_values", {"range": "Sheet1!A1:B2", "values": [["Name", "Age"], ["Ada", 36]], "rows": 2})
    assert cells == {"kind": "table", "title": "Sheet1!A1:B2", "rows": [["Name", "Age"], ["Ada", "36"]], "truncated": False}
    assert views.build(UID, CID, "gmail", "some_future_tool", {"x": 1}) is None


def test_view_links_are_only_google_https_hosts():
    assert views.link("https://docs.google.com/document/d/x/edit") and views.link("https://meet.google.com/abc")
    for bad in ("http://docs.google.com/x", "https://evil.example/docs.google.com", "https://user@docs.google.com/x", "javascript:alert(1)", None):
        assert views.link(bad) is None
    row = views.event_row({"summary": "x", "htmlLink": "https://evil.example/event"})
    assert row["url"] is None


# ---------- Google Drive ----------
def test_drive_query_is_built_from_typed_fields_with_quotes_escaped():
    q = rest.drive_query({"text": "it's \\ done", "folderId": "F1", "foldersOnly": True})
    assert q == "trashed = false and fullText contains 'it\\'s \\\\ done' and 'F1' in parents and mimeType = 'application/vnd.google-apps.folder'"
    assert "trashed" not in rest.drive_query({"includeTrashed": True, "name": "x"})


def test_drive_search_and_folder_listing(google):
    google.route("GET", "/drive/v3/files", {"files": [{"id": "f1", "name": "Budget", "mimeType": "application/vnd.google-apps.spreadsheet", "size": "10", "owners": [{"displayName": "Ada"}], "webViewLink": "https://docs.google.com/spreadsheets/d/f1/edit"}]})
    found = call("drive", "search_files", {"text": "budget"})["structuredContent"]["files"][0]
    assert found == {"fileId": "f1", "name": "Budget", "mimeType": "application/vnd.google-apps.spreadsheet", "kind": "Google Sheet", "modifiedTime": None, "size": 10, "parents": [],
                     "url": "https://docs.google.com/spreadsheets/d/f1/edit", "shared": False, "trashed": False, "owner": "Ada"}
    assert google.requests[-1].url.params["q"] == "trashed = false and fullText contains 'budget'" and google.requests[-1].url.params["supportsAllDrives"] == "true"
    call("drive", "list_folder", {})
    assert "'root' in parents" in google.requests[-1].url.params["q"] and google.requests[-1].url.params["orderBy"] == "folder,name"


def test_drive_reads_google_files_as_text_and_refuses_binaries(google):
    google.route("GET", "/drive/v3/files/d1", {"id": "d1", "name": "Notes", "mimeType": "application/vnd.google-apps.document"})
    google.route("GET", "/drive/v3/files/d1/export", lambda r: {"unused": True})
    real = google.handler
    def handler(request):
        if request.url.path.endswith("/export"): google.requests.append(request); return httpx.Response(200, content=b"Hello from Drive")
        return real(request)
    google.handler = handler
    value = call("drive", "read_file", {"fileId": "d1"})["structuredContent"]
    assert value["text"] == "Hello from Drive" and value["readable"] and google.requests[-1].url.params["mimeType"] == "text/plain"
    google.route("GET", "/drive/v3/files/p1", {"id": "p1", "name": "photo.jpg", "mimeType": "image/jpeg"})
    value = call("drive", "read_file", {"fileId": "p1"})["structuredContent"]
    assert not value["readable"] and "can't be read as text" in value["note"]


def test_drive_sharing_is_per_person_and_never_public():
    share = next(t for t in rest.DRIVE_TOOLS if t.name == "share_file")
    assert share.inputSchema["properties"]["role"]["enum"] == ["reader", "commenter", "writer"] and "type" not in share.inputSchema["properties"]
    names = {t.name for t in rest.DRIVE_TOOLS}
    assert "delete_file" not in names and {"trash_file", "restore_file"} <= names


def test_drive_has_no_mcp_server(monkeypatch):
    monkeypatch.setenv("ORBIT_GOOGLE_TRANSPORT", "mcp")
    async def token(uid, cid): return "t"
    monkeypatch.setattr(transport.auth, "access_token", token)
    with pytest.raises(WorkspaceError) as caught: asyncio.run(transport.call(UID, CID, "drive", "search_files", {}, None))
    assert caught.value.detail["code"] == "unsupported" and "REST" in caught.value.detail["message"]


def test_drive_views_and_review_targets(google):
    view = views.build(UID, CID, "drive", "read_file", {"name": "Notes", "readable": True, "text": "Hi", "url": "https://docs.google.com/document/d/d1/edit"})
    assert view["kind"] == "text" and view["linkLabel"] == "Open in Google Drive"
    assert views.link("https://drive.google.com/file/d/x/view")
    people = views.build(UID, CID, "drive", "list_permissions", {"permissions": [{"type": "user", "role": "writer", "displayName": "Ada", "emailAddress": "ada@x.com"}]})
    assert people["rows"][0] == {"title": "Ada", "detail": "Editor", "meta": "ada@x.com", "url": None}
    google.route("GET", "/drive/v3/files/f1", {"id": "f1", "name": "Budget", "mimeType": "application/pdf", "owners": [{"displayName": "Ada"}], "shared": True})
    targets = asyncio.run(rest.describe_drive_target(UID, CID, {"fileId": "f1", "newParentId": "root"}))
    assert targets == {"fileId": {"name": "Budget", "kind": "PDF", "owner": "Ada", "shared": True}, "newParentId": {"name": "My Drive", "kind": "Folder"}}


def test_mail_thread_files_use_a_stable_part_reference():
    """Gmail issues a new attachmentId on every fetch (seen live on 25 Nov 2026), so the card carries p_<partId>."""
    card = intents.thread({"id": "t1", "messages": [{"id": "m1", "attachments": [{"filename": "a.pdf", "mimeType": "application/pdf", "size": 5, "attachmentId": "volatile", "partId": "1.2"}]}]})
    assert card["messages"][0]["files"] == [{"name": "a.pdf", "mimeType": "application/pdf", "size": 5, "messageId": "m1", "attachmentId": "p_1_2"}]
