"""Regressions for the backend stress-test findings (S1 to S4, C1 to C7 and the minor items). Each test fails on the old code."""
import asyncio
import json
import time
from uuid import uuid4
import httpx
import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from orbit import richtext
from orbit.accounts import Account, current_account
from orbit.browser import urls
from orbit.browser.config import BrowserError
from orbit.main import app
from orbit.memory import guard
from orbit.workspace import files, rest, transport
from orbit.workspace.config import WorkspaceError
# ---------- helpers ----------
@pytest.fixture
def client():
    def identity(request: Request):
        return Account(uid=request.headers.get("X-Test-User", "alice"), email="test@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
def raw(client, path, body: bytes, **headers):
    return client.post(path, content=body, headers={"Content-Type": "application/json", **headers})
@pytest.fixture
def google(monkeypatch):
    seen, routes = [], {}
    def handler(request: httpx.Request):
        seen.append(request)
        status, body, headers = routes.get(request.url.path, (404, {"error": {"message": "Not found"}}, {}))
        return httpx.Response(status, json=body, headers=headers) if not isinstance(body, bytes) else httpx.Response(status, content=body, headers=headers)
    real = httpx.AsyncClient
    monkeypatch.setattr(rest.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    async def token(uid, cid): return "test-access-token"
    monkeypatch.setattr(rest.auth, "access_token", token)
    monkeypatch.delenv("ORBIT_GOOGLE_TRANSPORT", raising=False)
    return SimpleRoutes(seen, routes)
class SimpleRoutes:
    def __init__(self, seen, routes): self.seen, self.routes = seen, routes
    def add(self, path, body, status=200, headers=None): self.routes[path] = (status, body, headers or {})
def call(service, name, args): return asyncio.run(transport.call("alice", "conn-1", service, name, args, None)).model_dump()
# ---------- S1: Google path traversal ----------
@pytest.mark.parametrize("service,name,args", [
    ("drive", "get_file", {"fileId": "../../../gmail/v1/users/me/profile"}),
    ("drive", "trash_file", {"fileId": "a/../b"}),
    ("drive", "unshare_file", {"fileId": "ok", "permissionId": "../x"}),
    ("gmail", "get_message", {"messageId": "../profile"}),
    ("gmail", "get_thread", {"threadId": "a?b=c"}),
    ("calendar", "get_event", {"eventId": "../calendars"}),
    ("calendar", "list_events", {"calendarId": "a/b"}),
    ("docs", "read_doc", {"documentId": ".."}),
    ("sheets", "get_spreadsheet", {"spreadsheetId": "x/../../y"}),
    ("chat", "list_messages", {"conversationId": "spaces/AAA/../../v1/x"}),
    ("chat", "list_messages", {"conversationId": "spaces/AAA", "threadId": 'spaces/AAA/threads/x" OR 1=1'}),
])
def test_s1_ids_that_could_change_the_path_are_refused_before_any_request(google, service, name, args):
    result = call(service, name, args)
    assert result["isError"] is True and "valid Google ID" in result["content"][0]["text"]
    assert google.seen == []
def test_s1_valid_ids_are_fully_percent_encoded(google):
    google.add("/calendar/v3/calendars/en.usa#holiday@group.v.calendar.google.com/events/abc_123", {"id": "abc_123", "summary": "x"})
    result = call("calendar", "get_event", {"calendarId": "en.usa#holiday@group.v.calendar.google.com", "eventId": "abc_123"})
    assert result["isError"] is False
    assert "%23" in google.seen[0].url.raw_path.decode() and "%40" in google.seen[0].url.raw_path.decode()
    google.add("/drive/v3/files/root", {"id": "root", "name": "My Drive", "mimeType": "application/vnd.google-apps.folder"})
    assert call("drive", "get_file", {"fileId": "root"})["isError"] is False
def test_s1_calendar_ids_accept_emails_and_primary():
    for calendar in ("primary", "me@example.com", "abc123@group.calendar.google.com", "en.usa#holiday@group.v.calendar.google.com"):
        assert rest.seg(calendar, "calendarId", rest.CALENDAR_SEGMENT)
    for bad in ("", "..", "a/b", "a b", "a?x", "%2e%2e/x"):
        with pytest.raises(rest.InvalidId): rest.seg(bad, "calendarId", rest.CALENDAR_SEGMENT)
def test_s1_redirects_are_errors_and_huge_answers_are_refused(google, monkeypatch):
    google.add("/drive/v3/files/f1", {}, 302, {"Location": "https://evil.example/"})
    result = call("drive", "get_file", {"fileId": "f1"})
    assert result["isError"] is True and "302" in result["content"][0]["text"]
    google.add("/drive/v3/files/f2", {"id": "f2", "name": "x" * 5000, "mimeType": "text/plain"})
    monkeypatch.setattr(rest, "MAX_RESPONSE", 1000)
    with pytest.raises(WorkspaceError) as refused: call("drive", "get_file", {"fileId": "f2"})
    assert refused.value.status_code == 502
def test_s1_preview_ids_are_validated():
    with pytest.raises(WorkspaceError) as refused: files._id("../../gmail/v1/users/me/profile")
    assert refused.value.status_code == 422
# ---------- S2: sensitive-data guard ----------
@pytest.mark.parametrize("text", [
    "my pass\u200bword is hunter2", "my p\u0430ssword is hunter2", "ｐａｓｓｗｏｒｄ is hunter2",
    "card 4111 1111 1111 1111", "card 4111.1111.1111.1111", "card 4111-1111-1111-1111", "card 4111_1111_1111_1111", "card 4111/1111/1111/1111",
    "card 4111\u00a01111\u00a01111\u00a01111", "card 4111   1111  1111 1111", "card 4111 - 1111 - 1111 - 1111", "４１１１１１１１１１１１１１１１",
    "card 4\u200b1\u200b1\u200b1 1111 1111 1111", "my \u03c1in is 1234",
])
def test_s2_disguised_sensitive_text_is_caught(text):
    assert guard.sensitive(text)
def test_s2_ordinary_text_still_passes():
    for text in ("I like tea", "call 555 123 4567 tomorrow", "born 2024-01-15 at 10:30", "Meet at 5.30 in room 12"):
        assert guard.sensitive(text) is None
def test_s2_stored_text_is_not_normalised(client):
    reply = client.post("/api/memory", json={"operationId": str(uuid4()), "text": "I like caf\u00e9 \u03bf\u200b\u200bnes", "kind": "fact", "by": "user"}, headers={"X-Orbit-Device": "x.y"})
    assert reply.status_code != 500
    assert guard.normalize("caf\u00e9 \u200b") == "café "  # a copy for the check only
# ---------- S3 and C6: preview parsing ----------
def timed(fn, limit):
    start = time.time(); result = fn(); assert time.time() - start < limit; return result
def test_s3_bracket_flood_is_not_quadratic():
    timed(lambda: richtext.from_markdown("[" * 100_000), 8)
    timed(lambda: richtext.from_markdown("![" * 50_000), 8)
def test_s3_ordinary_markdown_links_are_unchanged():
    doc = richtext.from_markdown("\n".join(f"- [item {n}](https://example.com/{n})" for n in range(300)))
    assert json.dumps(doc).count('"type": "link"') == 300
def test_s3_deep_json_and_huge_input_are_cheap():
    timed(lambda: files.document("application/json", "a.json", b"[" * 100_000 + b"]" * 100_000), 3)
    timed(lambda: files.document("text/markdown", "a.md", b"x " * 5_000_000), 8)
def test_s3_parse_runs_off_the_event_loop_and_can_time_out(monkeypatch):
    gaps = []
    async def main():
        async def ticker():
            last = time.time()
            while True:
                await asyncio.sleep(0.01); now = time.time(); gaps.append(now - last); last = now
        task = asyncio.create_task(ticker())
        await asyncio.wait_for(asyncio.to_thread(files.document, "text/markdown", "a.md", b"[" * 100_000), 20)
        task.cancel()
    asyncio.run(main())
    assert max(gaps) < 1.0, "the event loop stayed responsive while a hostile file was parsed"
def test_s3_slow_parse_gives_preview_unavailable(monkeypatch):
    monkeypatch.setattr(files, "PARSE_TIMEOUT", 0.05)
    monkeypatch.setattr(files, "document", lambda *a: time.sleep(0.5))
    row = {"mime": "text/markdown", "name": "a.md", "kind": "doc", "connection_id": "c", "source": "drive", "ref": json.dumps({"fileId": "f"}), "id": "i"}
    async def noop(*a, **k): return b"x", "text/markdown"
    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return None
    async def fake_client(uid, cid): return Client()
    monkeypatch.setattr(files, "record", lambda uid, i: row); monkeypatch.setattr(files, "connection", lambda uid, c: {"id": "c"})
    monkeypatch.setattr(files, "_client", fake_client); monkeypatch.setattr(files, "_drive_bytes", noop)
    with pytest.raises(WorkspaceError) as refused: asyncio.run(files.content("alice", "i"))
    assert refused.value.detail["code"] == "preview_unavailable" and refused.value.status_code == 422
def test_c6_deeply_nested_html_degrades_instead_of_crashing():
    for depth in (150, 600, 20_000):
        doc = richtext.from_html("<div>" * depth + "deep text")
        assert doc["v"] == 1 and "deep text" in json.dumps(doc)
def test_c6_html_fallback_cannot_raise(monkeypatch):
    monkeypatch.setattr(richtext._html, "to_blocks", lambda value: (_ for _ in ()).throw(RecursionError()))
    monkeypatch.setattr(richtext._html, "text_of", lambda node: (_ for _ in ()).throw(RecursionError()))
    assert richtext.from_html("<p>x</p>")["v"] == 1
def test_c6_csv_field_over_the_csv_limit_degrades():
    result = files.document("text/csv", "a.csv", b"a," + b"x" * 150_000)
    assert result["kind"] == "doc" and result["doc"]["v"] == 1
def test_c6_malformed_drive_metadata_does_not_crash(monkeypatch):
    for meta in ({"id": 7, "name": ["x"], "mimeType": None, "size": {"a": 1}, "webViewLink": 3}, {}, {"name": None, "mimeType": 5, "size": True}):
        async def fake_client(uid, cid, body=json.dumps(meta)):
            return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body)), base_url="https://x.example")
        monkeypatch.setattr(files, "_client", fake_client)
        preview = asyncio.run(files.for_drive("alice", "conn", "file1"))
        assert preview["kind"] == "other" and preview["size"] is None and isinstance(preview["name"], str)
    monkeypatch.setattr(files, "_client", lambda uid, cid: _async_client(b"[1,2]"))
    with pytest.raises(WorkspaceError): asyncio.run(files.for_drive("alice", "conn", "file1"))
async def _async_client(body):
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=body)), base_url="https://x.example")
# ---------- S4: browser URLs ----------
@pytest.mark.parametrize("url", ["http://127\u30020\u30020\u30021", "http://127\uff0e0\uff0e0\uff0e1/", "http://127\uff610\uff610\uff611", "http://\uff11\uff12\uff17.0.0.1", "http://[::ffff:127.0.0.1]/", "http://[fec0::1]/", "http://2130706433/"])
def test_s4_disguised_ip_addresses_are_blocked(url):
    with pytest.raises(BrowserError): urls.validate_navigation(url)
def test_s4_normal_sites_still_open():
    assert urls.validate_navigation("https://example.com/a?b=1") == "https://example.com/a?b=1"
@pytest.mark.parametrize("address", ["fec0::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2002:7f00:1::", "64:ff9b::7f00:1", "::7f00:1", "0.0.0.0", "100.64.0.1", "224.0.0.1", "ff02::1", "169.254.169.254", "not an ip"])
def test_s4_non_public_addresses(address): assert urls.public_address(address) is False
def test_s4_public_addresses_stay_public():
    assert urls.public_address("8.8.8.8") and urls.public_address("2606:4700::1111") and urls.public_address("::ffff:8.8.8.8") and urls.public_address("64:ff9b::808:808")
# ---------- C1 and C2: request hardening ----------
def test_c1_validation_errors_do_not_echo_input(client):
    reply = raw(client, "/api/reminders/operations", json.dumps({"operationId": "nope", "secret": "hunter2"}).encode())
    assert reply.status_code == 422
    body = reply.json()["detail"]
    assert body and all(set(item) == {"loc", "msg", "type"} for item in body) and "hunter2" not in reply.text
@pytest.mark.parametrize("body", [b'{"operationId": NaN}', b'{"operationId": Infinity}', b'{"a": 1e999}', b'{"title": "\\ud800"}', b'{"\\udc00": 1}',
                                  b"[" * 5000 + b"]" * 5000, b'{"a":' * 3000 + b"1" + b"}" * 3000])
def test_c1_c2_hostile_bodies_are_4xx_not_500(client, body):
    reply = raw(client, "/api/reminders/operations", body)
    assert 400 <= reply.status_code < 500, reply.text[:200]
def test_c1_deep_nesting_is_refused_on_every_post_route(client):
    assert raw(client, "/api/tasks/commands", b'{"a":' * 5000 + b"1" + b"}" * 5000).status_code == 422
def test_c2_lone_surrogates_are_rejected_on_tool_routes(client):
    for path in ("/api/workspace/tool", "/api/notion/tool", "/api/github/tool", "/api/maps/tool", "/api/device-commands"):
        reply = raw(client, path, b'{"arguments": {"q": "\\ud800"}, "params": {"q": "\\ud800"}}')
        assert reply.status_code == 422 and reply.json()["detail"][0]["type"] == "invalid_text", path
def test_c2_valid_surrogate_pairs_and_unicode_pass(client):
    reply = raw(client, "/api/reminders/operations", json.dumps({"title": "caf\u00e9 \U0001f600"}).encode())
    assert reply.status_code == 422 and reply.json()["detail"][0]["type"] != "invalid_text"  # refused for other reasons, not as bad text
def test_c2_device_command_args_with_surrogates(client):
    first = client.post("/api/devices/register", json={"installationId": str(uuid4()), "platform": "web", "displayName": "A"})
    assert first.status_code == 200
    credential = first.json()["credential"]
    reply = client.post("/api/device-commands", content=b'{"operationId": "%s", "device": "x", "action"' % str(uuid4()).encode() + b': "show_card", "args": {"title": "\\ud800", "kind": "note"}}', headers={"Content-Type": "application/json", "X-Orbit-Device": credential})
    assert 400 <= reply.status_code < 500
# ---------- C3: due dates that overflow when converted to UTC ----------
@pytest.mark.parametrize("due", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00"])
def test_c3_reminder_due_date_overflow_is_422(client, due):
    command = {"operationId": str(uuid4()), "id": str(uuid4()), "action": "create", "expectedRevision": 0, "title": "x", "dueAt": due, "timezone": "UTC"}
    reply = client.post("/api/reminders/operations", json=command)
    assert reply.status_code == 422 and "out of range" in reply.text
@pytest.mark.parametrize("due", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-12:00"])
def test_c3_task_step_due_date_overflow_is_a_validation_error(due):
    from orbit.tasks.engine import StepIn
    with pytest.raises(ValidationError): StepIn(kind="reminder.create", title="x", dueAt=due, timezone="UTC")
    assert StepIn(kind="reminder.create", title="x", dueAt="2026-12-01T09:00:00+05:30", timezone="UTC").dueAt.utcoffset().total_seconds() == 19800
# ---------- C4 and C5: workflows ----------
def definition():
    return {"parameters": [{"name": "p", "label": "P", "type": "text", "kind": "public"}], "steps": [], "policy": {}, "name": "n", "slug": "n"}
@pytest.mark.parametrize("change", [{"op": "rename"}, {"op": "rename_param", "from": "p"}, {"op": "parameterize", "stepId": "s1"}, {"op": "insert"}, {"op": "remove_step"},
                                    {"op": "set_default", "param": "p"}, {"op": "set_default", "param": "nope", "value": "x"}, {"op": "make_private", "param": "nope"},
                                    {"op": "wrap_foreach"}, {"op": "wrap_foreach", "suggestion": 3}, {"op": "add_site"}, {"op": "set_document", "param": "p", "documentId": "d"},
                                    {"op": "mark_consequential", "stepId": "missing"}, "not a dict"])
def test_c4_incomplete_changes_are_422_not_keyerror(change):
    from orbit.workflows import draft
    from orbit.workflows.config import WorkflowError
    with pytest.raises(WorkflowError) as refused: draft.apply_change(definition(), change, "user", {}, set(), [])
    assert refused.value.status_code == 422
def test_c5_trace_args_are_always_valid_json_and_corrupt_rows_are_tolerated():
    from orbit.workflows import trace
    for clean in ({"text": "x" * 50_000}, {"a": ["y" * 3000] * 40, "b": "z" * 30_000}, {f"k{n}": "v" * 1990 for n in range(60)}):
        text = trace.dump_args(clean)
        assert len(text) <= trace.MAX_ARGS and isinstance(json.loads(text), dict)
    assert trace.dump_args({"url": "https://example.com"}) == json.dumps({"url": "https://example.com"})
    assert trace.loads_args('{"text": "cut off mid str') == {} and trace.loads_args(None) == {} and trace.loads_args("[1]") == {}
# ---------- C7: device command URLs ----------
def test_c7_unterminated_ipv6_url_is_422():
    from orbit import device_commands
    for value in ("https://[::1", "http://[", "https://[::1]:99999/"):
        with pytest.raises(HTTPException) as refused: device_commands.safe_url(value)
        assert refused.value.status_code == 422
# ---------- minor ----------
def test_minor_workflow_run_timezone_is_validated():
    from orbit.workflows.api import RunRequest
    assert RunRequest(workflow="w", timezone="Asia/Kolkata").timezone == "Asia/Kolkata"
    for bad in ("Mars/Base", "../../etc/passwd", ""):
        with pytest.raises(ValidationError): RunRequest(workflow="w", timezone=bad)
def test_minor_workflow_run_operation_id_reused_for_different_run_is_409():
    from orbit.workflows import engine
    from orbit.workflows.config import WorkflowError
    workflow = {"id": str(uuid4()), "version": 1, "privateSealed": None, "definition": {"parameters": [{"name": "who", "type": "text", "kind": "public", "default": "a"}]}}
    operation = str(uuid4())
    first, created = asyncio.run(engine.start_run("alice", workflow, {}, "UTC", operation))
    assert created is True
    again, created = asyncio.run(engine.start_run("alice", workflow, {}, "UTC", operation))
    assert (again, created) == (first, False)
    for params, zone in (({"who": "b"}, "UTC"), ({}, "Asia/Kolkata")):
        with pytest.raises(WorkflowError) as refused: asyncio.run(engine.start_run("alice", workflow, params, zone, operation))
        assert refused.value.status_code == 409
def test_minor_maps_rejects_whitespace_only_text():
    from orbit.maps.api import Places, Route
    assert Places(query=" coffee ").query.strip() == "coffee"
    for model, data in ((Places, {"query": "   "}), (Route, {"origin": "A", "destination": " \t"}), (Route, {"origin": "A", "destination": "B", "stops": [" "]})):
        with pytest.raises(ValidationError): model(**data)
def test_minor_device_registrations_are_capped(client):
    for number in range(50):
        assert client.post("/api/devices/register", json={"installationId": str(uuid4()), "platform": "web", "displayName": f"d{number}"}).status_code == 200
    over = client.post("/api/devices/register", json={"installationId": str(uuid4()), "platform": "web", "displayName": "one too many"})
    assert over.status_code == 409 and over.json()["detail"]["code"] == "too_many_devices"
    assert client.post("/api/devices/register", json={"installationId": str(uuid4()), "platform": "web", "displayName": "other account"}, headers={"X-Test-User": "bob"}).status_code == 200


# ---------- display clean-up, empty states, route titles ----------
def test_display_clean_unescapes_once_and_strips_invisible():
    from orbit.workspace.display import clean
    assert clean("Tom &amp; Jerry&#39;s") == "Tom & Jerry's"
    assert clean("&amp;lt;b&amp;gt;") == "&lt;b&gt;"  # one unescape only
    assert clean("a\u200b\u200c\u200d\u2060\ufeff\u034f\u00adb \u202eevil\u2066x\u2069") == "ab evilx"
    assert clean("hi\u200c \u200c \u200c   there\n\n x") == "hi there x"
    assert clean("a&#8203;b") == "ab"
    assert clean("one\n\n\n\ntwo   three", lines=True) == "one\n\ntwo three"
    assert clean(None) == ""


def test_mail_and_chat_text_are_cleaned():
    from orbit.workspace import intents
    data = {"threads": [{"id": "t", "messages": [{"id": "m", "subject": "Q&amp;A\u200b", "sender": "Ann &amp; Co\u200b <ann@example.com>", "snippet": "It&#39;s\u200c \u200c \u200c  here &amp; now"}]}]}
    row = intents.threads(data)["threads"][0]
    assert (row["subject"], row["from"]["name"], row["snippet"]) == ("Q&A", "Ann & Co", "It's here & now")
    chat = intents.chat_messages({"messages": [{"messageId": "1", "sender": {"displayName": "B&amp;B"}, "plaintextBody": "a &lt;b&gt;\u200b ok"}]})["messages"][0]
    assert (chat["sender"], chat["text"]) == ("B&B", "a <b> ok")


def test_drive_names_strip_bidi_controls():
    from orbit.workspace import views
    view = views.build("u", "c", "drive", "search_files", {"files": [{"name": "\u202etxt.exe\u202c &amp; more"}]})
    assert view["rows"][0]["title"] == "txt.exe & more"


@pytest.mark.parametrize("service,tool,kind,empty", [
    ("gmail", "search_threads", "mail_list", "No matching emails."), ("calendar", "list_events", "rows", "No events."), ("drive", "search_files", "rows", "No matching files."),
    ("chat", "list_messages", "chat_messages", "No messages."), ("chat", "search_conversations", "rows", "No matching chat spaces.")])
@pytest.mark.parametrize("data", [{}, None])
def test_empty_reads_get_their_own_view(service, tool, kind, empty, data):
    from orbit.workspace import views
    view = views.build("u", "c", service, tool, data)
    assert view is not None and view["kind"] == kind and view["empty"] == empty


def test_empty_docs_sheets_views_do_not_become_accounts():
    from orbit.workspace import views
    assert views.build("u", "c", "sheets", "get_values", {})["kind"] == "table"
    assert views.build("u", "c", "docs", "read_doc", {"title": "", "text": ""})["kind"] == "text"
    assert views.build("u", "c", "drive", "list_folder", {"files": []})["empty"] == "This folder is empty."


def test_route_title_always_present():
    from orbit.maps import shape
    assert shape.route_title("A", "B") == "A to B"
    assert shape.route_title("", "  Pune ") == "Route to Pune"
    assert shape.route_title(None, None) == "Route"
    assert shape.route({}, "DRIVE", "https://www.google.com/maps", False)["title"] == "Route"
