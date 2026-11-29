"""Google requests the way models write them: Google's own field names, and files by the name the user said (seen live, 30 Nov 2026:
create_event with resource.start.dateTime was refused with an error that didn't say what to send)."""
import json
import time
from types import SimpleNamespace
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from orbit.main import app
from orbit.accounts import Account, current_account
from orbit.workspace import rest, transport
from orbit.workspace.config import SERVICES, seal
from orbit.workspace.store import database
SHEET, DOC, OTHER = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEFG", "1ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210zyxwVUT", "1OtherOtherOtherOtherOtherOtherOtherOther000"
@pytest.fixture
def google(tmp_path, monkeypatch):
    path = tmp_path / "client.json"; path.write_text(json.dumps({"web": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "fake"}}))
    monkeypatch.setenv("ORBIT_GOOGLE_OAUTH_CLIENT_FILE", str(path)); monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode()); monkeypatch.delenv("ORBIT_GOOGLE_TRANSPORT", raising=False)
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="orbit@example.invalid", emailVerified=True)
    state = SimpleNamespace(calls=[], files=[{"fileId": SHEET, "name": "Meridian quote", "kind": "Google Sheet"}, {"fileId": DOC, "name": "Meridian scope", "kind": "Google Doc"}], cid=str(uuid4()))
    async def catalog(uid, cid, service): return [Tool(name=t.name, inputSchema=t.inputSchema, annotations=ToolAnnotations(readOnlyHint=t.read)) for t in rest.TOOLS[service]]
    async def call(uid, cid, service, name, arguments, elicitation=None):
        state.calls.append((service, name, arguments))
        if name == "search_files":
            kind = {"application/vnd.google-apps.spreadsheet": "Google Sheet", "application/vnd.google-apps.document": "Google Doc"}[arguments["mimeType"]]
            return CallToolResult(content=[TextContent(type="text", text="ok")], structuredContent={"files": [f for f in state.files if f["kind"] == kind and arguments["name"].lower() in f["name"].lower()]}, isError=False)
        return CallToolResult(content=[TextContent(type="text", text="ok")], structuredContent={"accepted": True}, isError=False)
    monkeypatch.setattr(transport, "catalog", catalog); monkeypatch.setattr(transport, "call", call)
    with TestClient(app) as client:
        with database() as db:
            db.execute("INSERT INTO google_connections VALUES (?,?,?,?,?,?,?,?,?,'connected',?,?)", ("alice", state.cid, "google-one", "asha@example.invalid", "Work", json.dumps([]), json.dumps(list(SERVICES)), seal({"access_token": "a", "refresh_token": "r", "expires_at": time.time() + 3600}), 1, time.time(), time.time()))
            db.execute("INSERT INTO google_disclosures VALUES (?,?,?)", ("alice", "google_disclosure_v1", time.time()))
        state.ask = lambda service, tool, **arguments: client.post("/api/workspace/tool", json={"operation": "call", "service": service, "connectionId": state.cid, "toolName": tool, "arguments": arguments, "operationId": str(uuid4())}).json()
        state.args = lambda service, tool, **a: state.ask(service, tool, **a)["action"]["arguments"]
        yield state
    app.dependency_overrides.clear()
WANT = {"summary": "Meridian review", "startTime": "2026-12-03T16:00:00+05:30", "endTime": "2026-12-03T16:30:00+05:30"}
@pytest.mark.parametrize("given,extra", [
    ({"calendarId": "primary", "resource": {"summary": "Meridian review", "start": {"dateTime": WANT["startTime"]}, "end": {"dateTime": WANT["endTime"]}}}, {"calendarId": "primary"}),
    ({"title": "Meridian review", "start": WANT["startTime"], "end": WANT["endTime"]}, {}),
    ({"event": {"summary": "Meridian review", "startDateTime": WANT["startTime"], "endDateTime": WANT["endTime"]}}, {}),
    ({"summary": "Meridian review", "start": {"dateTime": WANT["startTime"], "timeZone": "Asia/Kolkata"}, "end": {"dateTime": WANT["endTime"], "timeZone": "Asia/Kolkata"}}, {"timeZone": "Asia/Kolkata"}),
    ({"summary": "Meridian review", "startTime": WANT["startTime"], "durationMinutes": 30}, {}),
    ({**WANT, "attendees": [{"email": "priya@example.invalid"}]}, {"attendees": ["priya@example.invalid"]}),
    (WANT, {})])
def test_calendar_events_in_googles_own_shape_become_orbits(google, given, extra):
    action = google.ask("calendar", "create_event", **given)["action"]
    assert action["status"] == "pending" and action["arguments"] == {**WANT, **extra}
def test_all_day_events_and_searches_in_googles_shape(google):
    assert google.args("calendar", "create_event", summary="Off", start={"date": "2026-12-03"}, end={"date": "2026-12-04"}) == {"summary": "Off", "startTime": "2026-12-03", "endTime": "2026-12-04"}
    assert google.args("calendar", "list_events", timeMin="2026-12-03T00:00:00Z", timeMax="2026-12-04T00:00:00Z", maxResults=5, q="review") == {"startTime": "2026-12-03T00:00:00Z", "endTime": "2026-12-04T00:00:00Z", "pageSize": 5, "fullText": "review"}
@pytest.mark.parametrize("given", [
    {"spreadsheetId": "Meridian quote", "range": "Sheet1!B3", "values": [["5300"]]}, {"spreadsheetName": "meridian quote", "range": "Sheet1!B3", "values": "5300"},
    {"title": "Meridian quote", "cell": "Sheet1!B3", "value": "5300"}, {"spreadsheetId": f"https://docs.google.com/spreadsheets/d/{SHEET}/edit#gid=0", "range": "Sheet1!B3", "requestBody": {"values": [["5300"]]}},
    {"spreadsheetId": SHEET, "range": "Sheet1!B3", "values": ["5300"]}])
def test_a_sheet_named_by_the_user_is_found_and_values_take_any_shape(google, given):
    action = google.ask("sheets", "update_values", **given)["action"]
    assert action["status"] == "pending" and action["arguments"] == {"spreadsheetId": SHEET, "range": "Sheet1!B3", "values": [["5300"]]}
def test_reading_a_sheet_by_name_needs_no_range(google):
    assert google.args("sheets", "get_values", spreadsheetId="Meridian quote") == {"spreadsheetId": SHEET, "range": "A1:Z200"}
@pytest.mark.parametrize("tool,given,meant", [
    ("append_text", {"documentName": "Meridian scope", "content": "Accessibility"}, {"documentId": DOC, "text": "Accessibility"}),
    ("replace_text", {"documentId": "Meridian scope", "findText": "three rounds", "replaceText": "two rounds"}, {"documentId": DOC, "find": "three rounds", "replace": "two rounds"}),
    ("replace_text", {"title": "Meridian scope", "replaceAllText": {"containsText": {"text": "three rounds"}, "replaceText": "two rounds"}}, {"documentId": DOC, "find": "three rounds", "replace": "two rounds"}),
    ("read_doc", {"name": "Meridian scope"}, {"documentId": DOC})])
def test_a_doc_named_by_the_user_is_found(google, tool, given, meant):
    assert google.args("docs", tool, **given) == meant
def test_the_review_and_its_question_name_the_file_and_the_change(google):
    prompt = google.ask("sheets", "update_values", spreadsheetId="Meridian quote", range="Sheet1!B3", values=[["5300"]])["action"]["preview"]["approvalPrompt"]
    assert "Meridian quote" in prompt and "B3" in prompt and "5300" in prompt
    assert "Meridian scope" in google.ask("docs", "append_text", documentId="Meridian scope", text="Accessibility")["action"]["preview"]["approvalPrompt"]
    preview = google.ask("calendar", "create_event", **WANT)["action"]["preview"]
    assert "Meridian review" in preview["approvalPrompt"] and preview["approvalPrompt"].startswith(preview["summary"]), "the same sentence names the change in a group and afterwards"
def test_two_files_with_one_name_or_only_a_near_name_are_never_guessed(google):
    google.files.append({"fileId": OTHER, "name": "Meridian quote", "kind": "Google Sheet"})
    detail = google.ask("sheets", "update_values", spreadsheetId="Meridian quote", range="B3", values=[["1"]])["detail"]
    assert detail["code"] == "invalid_arguments" and SHEET in detail["message"] and OTHER in detail["message"]
    detail = google.ask("docs", "append_text", documentId="Meridian", text="x")["detail"]
    assert detail["code"] == "invalid_arguments" and "Meridian scope" in detail["message"]
    assert not [c for c in google.calls if c[1] in ("update_values", "append_text")]
def test_a_real_id_is_used_without_a_search(google):
    google.ask("sheets", "update_values", spreadsheetId=SHEET, range="B3", values=[["1"]])
    assert not [c for c in google.calls if c[1] == "search_files"]
def test_a_wrong_request_says_which_fields_to_send(google):
    detail = google.ask("calendar", "create_event", summary="Review", colour="red")["detail"]
    assert detail["code"] == "invalid_arguments" and "startTime" in detail["message"] and "summary" in detail["message"]
def test_two_names_for_one_field_are_refused(google):
    assert google.ask("calendar", "create_event", **WANT, title="Other")["detail"]["code"] == "invalid_arguments"
def test_the_tools_the_model_may_call_at_once_exist_with_those_fields():
    """The instruction lists fields so the model needs no discovery; they must be the real ones."""
    import re
    from orbit.workspace.config import ROOT
    text = json.loads((ROOT / "shared/config/workspace-tool.json").read_text())["instruction"]
    listed = re.findall(r"\b(create_event|list_events|get_values|update_values|append_values|read_doc|append_text|replace_text) \{([^}]*)\}", text)
    assert len(listed) == 8
    tools = {tool.name: tool for group in rest.TOOLS.values() for tool in group}
    for name, fields in listed:
        named = {field.strip().rstrip("?"): field.strip().endswith("?") for field in fields.split(",")}
        schema = tools[name].inputSchema
        assert set(named) <= set(schema["properties"]), name
        required = set(schema.get("required") or []) - ({"range"} if name == "get_values" else set())
        assert required <= {field for field, optional in named.items() if not optional}, name
def test_times_without_a_zone_are_refused_before_review_not_after_approval(google):
    detail = google.ask("calendar", "create_event", summary="Review", startTime="2026-12-03T16:00:00", endTime="2026-12-03T16:30:00")["detail"]
    assert detail["code"] == "invalid_arguments" and "+05:30" in detail["message"]
    assert google.ask("calendar", "create_event", summary="Review", startTime="2026-12-03T16:00:00", endTime="2026-12-03T16:30:00", timeZone="Asia/Kolkata")["action"]["status"] == "pending"
def test_an_event_without_an_end_is_an_hour_and_the_review_shows_it(google):
    assert google.args("calendar", "create_event", summary="Review", startTime="2026-12-03T16:00:00+05:30")["endTime"] == "2026-12-03T17:00:00+05:30"
def test_a_finished_change_has_a_card_with_a_link_not_raw_json(google):
    from orbit.workspace import views
    event = views.build("u", "c", "calendar", "create_event", {"eventId": "e", "summary": "Meridian review", "start": {"dateTime": "2026-12-03T16:00:00+05:30"}, "end": {"dateTime": "2026-12-03T16:30:00+05:30"}, "htmlLink": "https://www.google.com/calendar/event?eid=1"})
    assert event["title"] == "Added to your calendar" and event["rows"][0] == {"title": "Meridian review", "detail": "Thu 03 Dec, 16:00–16:30", "meta": "", "url": "https://www.google.com/calendar/event?eid=1"}
    sheet = views.build("u", "c", "sheets", "update_values", {"updatedRange": "Sheet1!B3", "updatedCells": 1, "url": f"https://docs.google.com/spreadsheets/d/{SHEET}/edit"}, "Meridian quote")
    assert sheet["title"] == "Sheet updated" and sheet["rows"][0]["title"] == "Meridian quote" and "Sheet1!B3" in sheet["rows"][0]["detail"] and sheet["rows"][0]["url"].endswith("/edit")
    doc = views.build("u", "c", "docs", "append_text", {"documentId": DOC, "status": "text_appended", "url": f"https://docs.google.com/document/d/{DOC}/edit"}, "Meridian scope")
    assert doc["title"] == "Document updated" and doc["rows"][0]["title"] == "Meridian scope" and doc["rows"][0]["url"]
