"""Spoken and typed confirmations (docs/features/confirmations.md): every approval route accepts and records `via`
(card, voice or typed), refuses other values, and still refuses a changed review. Prompts come from shared/config/confirmations.json."""
import json
from uuid import uuid4
import pytest
from cryptography.fernet import Fernet
from fastapi import Request
from fastapi.testclient import TestClient
from orbit import confirmations
from orbit.accounts import Account, current_account
from orbit.browser import config as browser_config, gateway as browser_gateway, scope as browser_scope, sessions
from orbit.main import app
from orbit.tasks import store as task_store
from orbit.workspace import gateway as workspace_gateway
from browser_fake import FakeBrowser
from task_helpers import Clock, Device, install_identity, submitted
from memory_helpers import KEY, remember, turn_on
import test_github
import test_workspace
from test_github import github, connect as github_connect, approve as github_approve, wait as github_wait  # noqa: F401  (github is a fixture)
from test_google_curated import google, prepare_mail, wait as google_wait  # noqa: F401  (google is a fixture)
from test_workflows import record_form_session, post as workflow_post, get as workflow_get
WAYS = ("card", "voice", "typed")
workspace = pytest.fixture(name="workspace")(test_workspace.setup.__wrapped__)
def detail(reply): return reply.json()["detail"]
# ---------- the shared helper ----------
def test_prompts_come_from_the_shared_config_and_fill_their_placeholders():
    config = json.loads((confirmations.Path(__file__).resolve().parents[2] / "shared/config/confirmations.json").read_text())
    assert confirmations.PROMPTS == config["prompts"]
    assert confirmations.prompt("single", summary="Comment on #3.") == "Comment on #3. Should I go ahead? Say yes or no."
    assert confirmations.prompt("gmailSend", recipients="a@x.test, b@x.test") == "Send this email to a@x.test, b@x.test? Say yes or no."
    assert confirmations.prompt("typed", text="ada/site") == "Type ada/site in the message box to confirm, or say no to cancel."
    assert confirmations.prompt("single", summary="Line one\nline two") == "Line one line two Should I go ahead? Say yes or no."
# ---------- Google ----------
@pytest.mark.parametrize("via", WAYS)
def test_google_write_approval_records_how_the_user_said_yes(workspace, via):
    client, _, cid, _, calls, _ = workspace
    action = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    assert action["preview"]["approvalPrompt"] == "Run Google Sheets’s update values. Should I go ahead? Say yes or no."
    assert action["approvedVia"] is None and "approvedVia" not in action["preview"]
    reply = client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"], "via": via})
    assert reply.status_code == 200, reply.text
    done = test_workspace.wait(client, action["id"])
    assert done["status"] == "succeeded" and done["approvedVia"] == via and len(calls) == 1
def test_google_approval_defaults_to_the_card_and_refuses_other_values(workspace):
    client, _, cid, _, calls, _ = workspace
    action = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    for bad in ("model", "", None, "Voice"):
        assert client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"], "via": bad}).status_code == 422
    assert client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"], "extra": 1}).status_code == 422
    assert calls == [] and client.get(f"/api/workspace/actions/{action['id']}").json()["action"]["status"] == "pending"
    assert client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"]}).status_code == 200
    assert test_workspace.wait(client, action["id"])["approvedVia"] == "card"
def test_google_changed_digest_still_fails_with_a_spoken_yes(workspace):
    client, _, cid, _, calls, _ = workspace
    action = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    reply = client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": "0" * 64, "via": "voice"})
    assert reply.status_code == 409 and detail(reply)["code"] == "review_changed" and calls == []
    assert client.get(f"/api/workspace/actions/{action['id']}").json()["action"]["approvedVia"] is None
@pytest.mark.parametrize("via", WAYS)
def test_google_rejection_records_via(workspace, via):
    client, _, cid, _, calls, _ = workspace
    action = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    assert client.post(f"/api/workspace/actions/{action['id']}/cancel", json={"via": "robot"}).status_code == 422
    cancelled = client.post(f"/api/workspace/actions/{action['id']}/cancel", json={"via": via}).json()["action"]
    assert cancelled["status"] == "cancelled" and cancelled["decidedVia"] == via and calls == []
def test_google_cancel_still_works_without_a_body(workspace):
    client, _, cid, _, _, _ = workspace
    action = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    cancelled = client.post(f"/api/workspace/actions/{action['id']}/cancel").json()["action"]
    assert cancelled["status"] == "cancelled" and cancelled["decidedVia"] == "card"
@pytest.mark.parametrize("via", WAYS)
def test_google_elicitation_answer_records_via(workspace, monkeypatch, via):
    from mcp.types import CallToolResult, ElicitRequestFormParams, TextContent
    from orbit.workspace import transport
    client, _, cid, _, calls, _ = workspace
    async def confirm_call(uid, cid, service, name, args, callback):
        result = await callback(None, ElicitRequestFormParams(message="Confirm this change", requestedSchema={"type": "object", "properties": {"confirm": {"type": "boolean"}}, "required": ["confirm"]}))
        if result.action == "accept": calls.append("confirmed")
        return CallToolResult(content=[TextContent(type="text", text="Done")], isError=False)
    monkeypatch.setattr(transport, "call", confirm_call)
    value = client.post("/api/workspace/tool", json=test_workspace.request(cid)).json()["action"]
    client.post(f"/api/workspace/actions/{value['id']}/approve", json={"digest": value["digest"]})
    waiting = test_workspace.wait(client, value["id"])
    body = {"choice": "accept", "content": {"confirm": True}, "challengeId": waiting["confirmation"]["challengeId"]}
    assert client.post(f"/api/workspace/actions/{value['id']}/confirm", json={**body, "via": "robot"}).status_code == 422
    assert client.post(f"/api/workspace/actions/{value['id']}/confirm", json={**body, "via": via}).status_code == 200
    done = test_workspace.wait(client, value["id"])
    assert done["status"] == "succeeded" and done["decidedVia"] == via and calls == ["confirmed"]
def test_gmail_send_prompt_names_every_to_and_cc_address_and_records_via(google):
    action = prepare_mail(google, cc=["new.person@example.test"])
    assert action["preview"]["approvalPrompt"] == "Send this email to alex@example.test, new.person@example.test? Say yes or no."
    stale = google.client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": "f" * 64, "via": "voice"})
    assert stale.status_code == 409 and not google.gmail_rest
    sent = google.client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"], "via": "voice"}).json()["action"]
    assert sent["status"] == "sending_scheduled" and sent["approvedVia"] == "voice"
    assert google_wait(google, action["id"])["status"] == "succeeded"
    assert google.client.get(f"/api/workspace/actions/{action['id']}").json()["action"]["approvedVia"] == "voice"
def test_gmail_undo_records_via(google):
    action = prepare_mail(google)
    google.client.post(f"/api/workspace/actions/{action['id']}/approve", json={"digest": action["digest"], "via": "typed"})
    undone = google.client.post(f"/api/workspace/actions/{action['id']}/cancel", json={"via": "voice"}).json()["action"]
    assert undone["status"] == "cancelled" and undone["decidedVia"] == "voice" and undone["approvedVia"] == "typed"
def test_google_draft_and_chat_prompts_say_what_will_happen():
    from types import SimpleNamespace
    summary = workspace_gateway.approval_prompt
    tool = SimpleNamespace(name="gmail.create_draft")
    mail = {"emailPreview": {"to": "a@x.test", "subject": "Hi"}}
    assert summary("gmail", tool, mail) == "Create a Gmail draft to a@x.test with the subject “Hi”. Should I go ahead? Say yes or no."
    assert summary("chat", SimpleNamespace(name="send_message"), {"chatPreview": {"conversation": "Design"}}) == "Post this message in Design. Should I go ahead? Say yes or no."
# ---------- GitHub ----------
@pytest.fixture
def repo_account(github):
    client, fake, _ = github
    fake.repo("ada/site"); fake.issue("ada/site", 3, "Fix login"); fake.pull("ada/site", 4, "Speed up build", sha="sha-4")
    return client, fake, github_connect(client, fake, label="Personal")["id"]
def github_review(client, cid, name="comment", **params):
    params = params or {"repo": "ada/site", "number": 3, "body": "Fixed"}
    reply = test_github.intent(client, name, cid, **params)
    assert reply.status_code == 200, reply.text
    return reply.json()["action"]
@pytest.mark.parametrize("via", WAYS)
def test_github_approval_records_via(repo_account, via):
    client, _, cid = repo_account
    review = github_review(client, cid)
    assert review["approvalPrompt"] == review["preview"]["approvalPrompt"] == "Comment on #3 in ada/site. Should I go ahead? Say yes or no."
    assert review["requiresTypedConfirmation"] is False
    assert client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "via": "robot"}).status_code == 422
    assert client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "via": via}).status_code == 200
    done = github_wait(client, review["id"])
    assert done["status"] == "succeeded" and done["approvedVia"] == via
def test_github_changed_digest_still_fails_with_a_spoken_yes(repo_account):
    client, fake, cid = repo_account
    review = github_review(client, cid)
    reply = client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": "0" * 64, "via": "voice"})
    assert reply.status_code == 409 and detail(reply)["code"] == "review_changed"
def test_github_head_change_still_fails_with_a_spoken_yes(repo_account):
    client, fake, cid = repo_account
    review = github_review(client, cid, "merge_pr", repo="ada/site", number=4, method="squash")
    fake.push("ada/site", 4, "sha-5")
    reply = client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "typedConfirmation": "ada/site", "via": "typed"})
    assert reply.status_code == 409 and detail(reply)["code"] == "review_changed"
def test_github_typed_prompt_names_the_repository_and_voice_cannot_confirm_it(repo_account):
    client, fake, cid = repo_account
    review = github_review(client, cid, "merge_pr", repo="ada/site", number=4, method="squash")
    assert review["requiresTypedConfirmation"] is True
    assert review["approvalPrompt"] == "Type ada/site in the message box to confirm, or say no to cancel."
    spoken = client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "via": "voice"})
    assert spoken.status_code == 409 and detail(spoken)["code"] == "typed_confirmation_required"
    wrong = client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "typedConfirmation": "site", "via": "typed"})
    assert wrong.status_code == 409 and detail(wrong)["code"] == "typed_confirmation_required"
    assert client.get(f"/api/github/actions/{review['id']}").json()["action"]["status"] == "pending"
    typed = client.post(f"/api/github/actions/{review['id']}/approve", json={"digest": review["digest"], "typedConfirmation": "ada/site", "via": "typed"})
    assert typed.status_code == 200, typed.text
    assert github_wait(client, review["id"])["approvedVia"] == "typed"
@pytest.mark.parametrize("via", WAYS)
def test_github_rejection_records_via(repo_account, via):
    client, _, cid = repo_account
    review = github_review(client, cid)
    assert client.post(f"/api/github/actions/{review['id']}/cancel", json={"via": "robot"}).status_code == 422
    cancelled = client.post(f"/api/github/actions/{review['id']}/cancel", json={"via": via}).json()["action"]
    assert cancelled["status"] == "cancelled" and cancelled["decidedVia"] == via
# ---------- Notion (the pattern the others copy) ----------
def test_notion_rejection_accepts_via_and_notion_approval_still_validates_it():
    from orbit.notion import api as notion_api
    assert notion_api.Decision(via="voice").via == "voice" and notion_api.Decision().via == "card"
    with pytest.raises(ValueError): notion_api.Decision(via="model")
# ---------- Orbit browser ----------
@pytest.fixture
def bfake(monkeypatch):
    browser = FakeBrowser()
    monkeypatch.setattr(sessions, "CONNECTOR", browser.connector)
    monkeypatch.setitem(browser_config.LIMITS, "toolTimeoutSeconds", 2)
    monkeypatch.setenv("ORBIT_DATA_KEY", Fernet.generate_key().decode())
    browser_gateway._replays.clear(); browser_scope.ACTIVE.clear(); browser_scope.PRIVATE.clear()
    return browser
@pytest.fixture
def bclient(bfake):
    def identity(request: Request): return Account(uid=request.headers.get("X-Test-User", "alice"), email="t@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity
    with TestClient(app) as test_client: yield test_client
    app.dependency_overrides.clear()
def browse(client, **body):
    body.setdefault("operationId", str(uuid4()))
    reply = client.post("/api/browser/tool", json=body)
    assert reply.status_code == 200, reply.text
    return reply.json()
def open_page(client, url="https://shop.example/"):
    assert browse(client, operation="start")["status"] == "ok"
    return browse(client, operation="navigate", url=url)
def ref_of(snapshot, label):
    return next(line.split("[ref=")[1].split("]")[0] for line in snapshot.splitlines() if label in line and "[ref=" in line)
def stored_action(uid, identifier):
    from orbit.browser import store
    return store.public(store.get(uid, identifier))
@pytest.mark.parametrize("via", WAYS)
def test_browser_action_approval_records_via_and_carries_a_prompt(bclient, via):
    page = open_page(bclient)
    action = browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Add to basket"), element="Add")["action"]
    assert action["approvalPrompt"] == "Click button \"Add to basket\" on shop.example. Should I go ahead? Say yes or no."
    assert bclient.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": action["digest"], "via": "robot"}).status_code == 422
    stale = bclient.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": "0" * 64, "via": via})
    assert stale.status_code == 409 and detail(stale)["code"] == "review_changed"
    done = bclient.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": action["digest"], "via": via}).json()["action"]
    assert done["status"] == "succeeded" and done["decidedVia"] == via and done["approvalPrompt"] is None
def test_browser_type_prompt_quotes_the_text_and_names_the_site(bclient):
    page = open_page(bclient, "https://forms.example/apply")
    action = browse(bclient, operation="type", ref=ref_of(page["snapshot"], '"Full name"'), element="Full name", text="python developer")["action"]
    assert action["approvalPrompt"] == "Type “python developer” into textbox \"Full name\" on forms.example. Should I go ahead? Say yes or no."
    submit = browse(bclient, operation="type", ref=ref_of(page["snapshot"], '"Email"'), element="Email", text="a@b.test", submit=True)["action"]
    assert submit["approvalPrompt"].startswith("Type “a@b.test” into textbox \"Email\" on forms.example and press Enter.")
@pytest.mark.parametrize("via", WAYS)
def test_browser_rejection_records_via(bclient, via):
    page = open_page(bclient)
    action = browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Add to basket"), element="Add")["action"]
    assert bclient.post(f"/api/browser/actions/{action['id']}/reject", json={"via": "robot"}).status_code == 422
    rejected = bclient.post(f"/api/browser/actions/{action['id']}/reject", json={"via": via}).json()["action"]
    assert rejected["status"] == "rejected" and rejected["decidedVia"] == via
def test_browser_reject_without_a_body_is_the_card(bclient):
    page = open_page(bclient)
    action = browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Add to basket"), element="Add")["action"]
    assert bclient.post(f"/api/browser/actions/{action['id']}/reject").json()["action"]["decidedVia"] == "card"
@pytest.mark.parametrize("via", WAYS)
def test_browser_page_dialog_accept_records_via(bclient, via):
    page = open_page(bclient, "https://dialogs.example/")
    clicked = browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Delete list"), element="Delete list")["action"]
    bclient.post(f"/api/browser/actions/{clicked['id']}/approve", json={"digest": clicked["digest"]})
    review = next(a for a in bclient.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval")
    assert review["approvalPrompt"].startswith("Accept the confirm dialog on dialogs.example.")
    done = bclient.post(f"/api/browser/actions/{review['id']}/approve", json={"digest": review["digest"], "via": via}).json()["action"]
    assert done["status"] == "succeeded" and done["decidedVia"] == via
def test_browser_dialog_dismiss_records_via(bclient):
    page = open_page(bclient, "https://dialogs.example/")
    clicked = browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Delete list"), element="Delete list")["action"]
    bclient.post(f"/api/browser/actions/{clicked['id']}/approve", json={"digest": clicked["digest"]})
    review = next(a for a in bclient.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval")
    rejected = bclient.post(f"/api/browser/actions/{review['id']}/reject", json={"via": "voice"}).json()["action"]
    assert rejected["status"] == "rejected" and rejected["decidedVia"] == "voice"
@pytest.mark.parametrize("via", WAYS)
def test_browser_batch_approval_and_rejection_record_via(bclient, via):
    page = open_page(bclient, "https://forms.example/apply")
    ids = [browse(bclient, operation="type", ref=ref_of(page["snapshot"], label), element=label, text=text)["action"]["id"] for label, text in (('"Full name"', "Ada"), ('"Email"', "ada@x.test"))]
    batch = browser_gateway.create_batch("alice", ids)
    assert bclient.post(f"/api/browser/batches/{batch['id']}/approve", json={"digest": batch["digest"], "via": "robot"}).status_code == 422
    assert bclient.post(f"/api/browser/batches/{batch['id']}/approve", json={"digest": "0" * 64, "via": via}).status_code == 409
    done = bclient.post(f"/api/browser/batches/{batch['id']}/approve", json={"digest": batch["digest"], "via": via}).json()
    assert [(a["status"], a["decidedVia"]) for a in done["actions"]] == [("succeeded", via)] * 2
    other = [browse(bclient, operation="click", ref=ref_of(page["snapshot"], "Submit application"), element="Submit application")["action"]["id"]]
    second = browser_gateway.create_batch("alice", other)
    assert bclient.post(f"/api/browser/batches/{second['id']}/reject", json={"via": "robot"}).status_code == 422
    rejected = bclient.post(f"/api/browser/batches/{second['id']}/reject", json={"via": via}).json()
    assert [(a["status"], a["decidedVia"]) for a in rejected["actions"]] == [("rejected", via)]
@pytest.mark.parametrize("via", WAYS)
def test_browser_screenshot_permission_records_via_and_has_a_prompt(bclient, via):
    open_page(bclient)
    asked = browse(bclient, operation="screenshot")
    assert asked["status"] == "permission_required" and asked["approvalPrompt"] == "Can Orbit see the Orbit browser for this session? Say yes or no."
    session = bclient.get("/api/browser/sessions/current").json()["session"]
    assert session["screenshotPrompt"] == asked["approvalPrompt"] and session["screenshotsDecidedVia"] is None
    assert bclient.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True, "via": "robot"}).status_code == 422
    allowed = bclient.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True, "via": via}).json()["session"]
    assert allowed["modelScreenshots"] is True and allowed["screenshotsDecidedVia"] == via and allowed["screenshotPrompt"] is None
    denied = bclient.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": False}).json()["session"]
    assert denied["modelScreenshots"] is False and denied["screenshotsDecidedVia"] == "card"
def test_browser_site_grants_stay_card_only(bclient):
    open_page(bclient)
    session = bclient.get("/api/browser/sessions/current").json()["session"]
    for via in WAYS:
        refused = bclient.post(f"/api/browser/sessions/{session['id']}/grants", json={"origin": session["origin"], "via": via})
        assert refused.status_code == 422, via
    assert bclient.get("/api/browser/sessions/current").json()["session"]["grants"] == []
    assert bclient.post(f"/api/browser/sessions/{session['id']}/grants", json={"origin": session["origin"]}).status_code == 200
# ---------- Workflows ----------
@pytest.mark.parametrize("via", WAYS)
def test_workflow_save_records_via_and_asks_with_the_drafts_name(bclient, bfake, via):
    record_form_session(bclient, bfake)
    draft = workflow_post(bclient, "/api/workflows/drafts", {"name": "Apply to form"})
    card = workflow_get(bclient, f"/api/workflows/drafts/{draft['id']}")
    assert card["approvalPrompt"] == "Save this as the workflow “Apply to form”? Say yes or no."
    path = f"/api/workflows/drafts/{draft['id']}/save"
    assert bclient.post(path, json={"digest": card["digest"], "via": "robot"}).status_code == 422
    assert bclient.post(path, json={"digest": card["digest"], "name": "Other", "via": via}).status_code == 422, "the name stays the draft's"
    stale = bclient.post(path, json={"digest": "0" * 64, "via": via})
    assert stale.status_code == 409 and detail(stale)["code"] == "review_changed"
    saved = bclient.post(path, json={"digest": card["digest"], "via": via}).json()
    assert saved["status"] == "saved" and saved["savedVia"] == via and saved["workflow"]["name"] == "Apply to form"
    from orbit.workflows.store import database
    with database() as db: assert db.execute("SELECT saved_via FROM workflows WHERE id=?", (saved["workflow"]["id"],)).fetchone()[0] == via
def test_workflow_choose_collect_and_answer_stay_card_only():
    from orbit.workflows import api
    for model in (api.Choice, api.Answer, api.Values):
        assert "via" not in model.model_fields, model.__name__
# ---------- Memory ----------
@pytest.fixture
def tclient(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(task_store, "clock", clock)
    monkeypatch.setenv("ORBIT_DATA_KEY", KEY)
    install_identity()
    with TestClient(app) as client: yield client
    app.dependency_overrides.clear()
@pytest.mark.parametrize("via", WAYS)
def test_memory_suggestion_confirm_and_dismiss_accept_via(tclient, via):
    phone = Device(tclient, platform="android", name="Android Pixel")
    turn_on(phone)
    ids = [remember(phone, f"I like {thing}", by="suggest").json()["memory"]["id"] for thing in ("tea", "jazz")]
    assert phone.post(f"/api/memory/{ids[0]}/confirm", json={"via": "robot"}).status_code == 422
    assert phone.post(f"/api/memory/{ids[0]}/dismiss", json={"via": "robot"}).status_code == 422
    saved = phone.post(f"/api/memory/{ids[0]}/confirm", json={"via": via}).json()["memory"]
    assert saved["status"] == "active" and saved["confirmedVia"] == via
    assert phone.post(f"/api/memory/{ids[1]}/dismiss", json={"via": via}).json() == {"dismissed": True}
def test_memory_confirm_without_a_body_is_the_card(tclient):
    phone = Device(tclient, platform="android", name="Android Pixel")
    turn_on(phone)
    memory_id = remember(phone, "I like tea", by="suggest").json()["memory"]["id"]
    assert phone.post(f"/api/memory/{memory_id}/confirm").json()["memory"]["confirmedVia"] == "card"
# ---------- Tasks ----------
@pytest.mark.parametrize("via", WAYS)
def test_task_plan_approval_and_rejection_record_via(tclient, via):
    web, phone = Device(tclient, platform="web", name="Chrome on Mac"), Device(tclient, platform="android", name="Android phone")
    task_id, task = submitted(web)
    digest = task["approval"]["digest"]
    assert phone.send("approve", task_id, task["revision"], {"digest": digest, "via": "robot"}).status_code in (400, 422)
    assert phone.send("approve", task_id, task["revision"], {"digest": "0" * 64, "via": via}).status_code == 409
    assert phone.send("approve", task_id, task["revision"], {"digest": digest, "via": via}).status_code == 200
    with task_store.database() as db: assert task_store.load(db, "alice", task_id)["approval"]["decidedVia"] == via
    second_id, second = submitted(web)
    assert phone.send("reject", second_id, second["revision"], {"via": "robot"}).status_code in (400, 422)
    assert phone.send("reject", second_id, second["revision"], {"via": via}).status_code == 200
    with task_store.database() as db: assert task_store.load(db, "alice", second_id)["approval"]["decidedVia"] == via
def test_task_approval_without_via_is_the_card(tclient):
    web = Device(tclient, platform="web", name="Chrome on Mac")
    task_id, task = submitted(web)
    assert web.send("approve", task_id, task["revision"], {"digest": task["approval"]["digest"]}).status_code == 200
    with task_store.database() as db: assert task_store.load(db, "alice", task_id)["approval"]["decidedVia"] == "card"
