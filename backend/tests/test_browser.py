import asyncio
import os
import shutil
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from orbit.accounts import Account, current_account
from orbit.browser import config, gateway, sessions, store
from orbit.browser.egress import EgressProxy
from orbit.main import app
from browser_fake import FakeBrowser


@pytest.fixture
def fake(monkeypatch):
    browser = FakeBrowser()
    monkeypatch.setattr(sessions, "CONNECTOR", browser.connector)
    monkeypatch.setitem(config.LIMITS, "toolTimeoutSeconds", 2)
    gateway._replays.clear()
    return browser


@pytest.fixture
def client(fake):
    def identity(request: Request):
        return Account(uid=request.headers.get("X-Test-User", "alice"), email="t@example.invalid", emailVerified=True)
    app.dependency_overrides[current_account] = identity
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def call(client, user="alice", **body):
    body.setdefault("operationId", str(uuid4()))
    response = client.post("/api/browser/tool", json=body, headers={"X-Test-User": user})
    assert response.status_code == 200, response.text
    return response.json()


def opened(client, url="https://shop.example/", user="alice"):
    assert call(client, user, operation="start")["status"] == "ok"
    return call(client, user, operation="navigate", url=url)


def ref(snapshot, label):
    for line in snapshot.splitlines():
        if label in line:
            return line.split("[ref=")[1].split("]")[0]
    raise AssertionError(label)


def approve(client, action, user="alice", digest=None):
    response = client.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": digest or action["digest"]}, headers={"X-Test-User": user})
    return response


def test_routes_require_orbit_authentication():
    with TestClient(app) as anonymous:
        assert anonymous.post("/api/browser/tool", json={"operation": "status"}).status_code == 401
        assert anonymous.get("/api/browser/sessions/current").status_code == 401


def test_read_operations_return_screened_untrusted_snapshot_and_no_screenshot(client, fake):
    page = opened(client)
    assert page["status"] == "ok" and page["title"] == "Shop" and page["untrustedData"] is True
    assert 'button "Add to basket"' in page["snapshot"]
    assert "screenshot" not in page and "Ran Playwright code" not in str(page)
    state = client.get("/api/browser/sessions/current").json()
    assert state["session"]["screenshot"].startswith("data:image/jpeg;base64,"), "Screenshots go to the owner's card only"
    assert state["notice"]
    found = call(client, operation="find", text="basket")
    assert found["status"] == "ok" and "Add to basket" in found["matches"]


def test_unknown_operations_and_raw_playwright_tools_are_rejected(client, fake):
    opened(client)
    for operation in ("evaluate", "browser_evaluate", "run_code", "upload", "fill_form"):
        assert client.post("/api/browser/tool", json={"operation": operation}).status_code == 422
    assert client.post("/api/browser/tool", json={"operation": "navigate", "url": "https://shop.example/", "filename": "/etc/x"}).status_code == 422
    assert all(name != "browser_evaluate" or args.get("function", "").startswith("(el) =>") for name, args in fake.calls)
    assert not any("filename" in args for _, args in fake.calls), "Orbit never asks Playwright to write files"


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/", "http://localhost/", "http://169.254.169.254/", "file:///etc/hosts", "https://example.org:8443/", "http://printer.local/"])
def test_private_and_non_web_destinations_are_blocked_before_navigation(client, fake, url):
    call(client, operation="start")
    result = call(client, operation="navigate", url=url)
    assert result["status"] == "url_blocked"
    assert fake.count("browser_navigate") == 0


def test_prompt_injection_page_is_not_passed_to_the_model(client, fake):
    result = opened(client, "https://evil.example/")
    assert result["status"] == "content_blocked" and "snapshot" not in result


def test_large_page_is_truncated(client, fake):
    result = opened(client, "https://big.example/")
    assert result["truncated"] is True and len(result["snapshot"]) == config.LIMITS["snapshotChars"]


def test_interaction_waits_for_card_approval_then_runs_once(client, fake):
    page = opened(client)
    proposed = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add to basket")
    assert proposed["status"] == "approval_required" and fake.count("browser_click") == 0
    action = proposed["action"]
    assert action["element"] == 'button "Add to basket"', "The card shows the backend's element line, not only the model's words"
    assert approve(client, action, digest="0" * 64).status_code == 409
    done = approve(client, action).json()["action"]
    assert done["status"] == "succeeded" and fake.count("browser_click") == 1
    again = approve(client, action).json()["action"]
    assert again["status"] == "succeeded" and fake.count("browser_click") == 1


def test_reject_and_expiry_never_execute(client, fake, monkeypatch):
    page = opened(client)
    target = ref(page["snapshot"], "Add to basket")
    action = call(client, operation="click", ref=target, element="Add")["action"]
    assert client.post(f"/api/browser/actions/{action['id']}/reject").json()["action"]["status"] == "rejected"
    assert approve(client, action).json()["action"]["status"] == "rejected"
    monkeypatch.setitem(config.LIMITS, "approvalSeconds", -1)
    expired = call(client, operation="click", ref=target, element="Add")["action"]
    assert approve(client, expired).json()["action"]["status"] == "expired"
    assert fake.count("browser_click") == 0


def test_concurrent_approvals_from_two_devices_execute_once(client, fake):
    page = opened(client)
    action = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")["action"]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: approve(client, action).json()["action"]["status"], range(4)))
    assert fake.count("browser_click") == 1
    assert "succeeded" in results


def test_page_change_between_review_and_approval_marks_stale(client, fake):
    page = opened(client)
    target = ref(page["snapshot"], "Add to basket")
    action = call(client, operation="click", ref=target, element="Add")["action"]
    fake.mutate(target, "Delete account")
    result = approve(client, action).json()["action"]
    assert result["status"] == "stale" and fake.count("browser_click") == 0


def test_timeout_during_interaction_is_unknown_and_never_retried(client, fake):
    page = opened(client)
    action = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")["action"]
    fake.delay["browser_click"] = 3
    assert approve(client, action).json()["action"]["status"] == "unknown"
    assert approve(client, action).json()["action"]["status"] == "unknown"
    assert fake.count("browser_click") == 1


def test_sensitive_fields_are_refused_without_creating_an_action(client, fake):
    page = opened(client)
    for label in ("Password", "Card number"):
        result = call(client, operation="type", ref=ref(page["snapshot"], label), element=label, text="hunter2")
        assert result["status"] == "sensitive_field" and "action" not in result
    assert fake.count("browser_type") == 0
    ok = call(client, operation="type", ref=ref(page["snapshot"], "Search"), element="Search", text="shoes")
    assert ok["status"] == "approval_required" and ok["action"]["text"] == "shoes"


def test_site_grant_covers_click_on_that_origin_only(client, fake):
    page = opened(client)
    session = client.get("/api/browser/sessions/current").json()["session"]
    assert client.post(f"/api/browser/sessions/{session['id']}/grants", json={"origin": "https://elsewhere.example"}).status_code == 409
    assert client.post(f"/api/browser/sessions/{session['id']}/grants", json={"origin": "https://shop.example"}).status_code == 200
    clicked = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")
    assert clicked["status"] == "succeeded" and clicked["action"]["decidedBy"] == "grant"
    typed = call(client, operation="type", ref=ref(page["snapshot"], "Search"), element="Search", text="x", submit=True)
    assert typed["status"] == "approval_required", "Typing never runs under a grant"
    enter = call(client, operation="press", key="Enter")
    assert enter["status"] == "approval_required", "Enter can submit forms, so it always needs review"
    snapshot = call(client, operation="snapshot")["snapshot"]
    moved = call(client, operation="click", ref=ref(snapshot, "Other site"), element="Other site")
    assert moved["status"] == "succeeded"
    other = call(client, operation="snapshot")["snapshot"]
    assert call(client, operation="click", ref=ref(other, "Go"), element="Go")["status"] == "approval_required"


def test_alerts_are_closed_and_reported(client, fake):
    page = opened(client)
    action = call(client, operation="click", ref=ref(page["snapshot"], "Show alert"), element="Show alert")["action"]
    done = approve(client, action).json()["action"]
    assert done["status"] == "succeeded" and "Are you sure?" in done["message"]
    assert ("browser_handle_dialog", {"accept": True}) in fake.calls  # an alert only has OK


def dialog_page(client, fake, button):
    page = opened(client, "https://dialogs.example/")
    action = call(client, operation="click", ref=ref(page["snapshot"], button), element=button)["action"]
    return approve(client, action).json()["action"]


def test_a_confirmation_waits_for_the_user_and_blocks_everything_else(client, fake):
    clicked = dialog_page(client, fake, "Delete list")
    assert clicked["status"] == "succeeded" and "answer it on the card" in clicked["message"]
    assert not any(name == "browser_handle_dialog" for name, _ in fake.calls), "a confirmation is never answered automatically"
    state = client.get("/api/browser/sessions/current").json()
    assert state["session"]["dialog"] == {"kind": "confirm", "message": "Delete this list? This can't be undone."}
    review = [a for a in state["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval"]
    assert len(review) == 1 and review[0]["element"] == 'confirm dialog: "Delete this list? This can\'t be undone."' and review[0]["submit"] is True
    for operation in ({"operation": "snapshot"}, {"operation": "scroll"}, {"operation": "navigate", "url": "https://other.example/"}):
        blocked = call(client, **operation)
        assert blocked["status"] == "dialog_open" and blocked["dialog"]["kind"] == "confirm" and blocked["action"]["id"] == review[0]["id"]
    assert not any(name == "browser_navigate" and args["url"] == "https://other.example/" for name, args in fake.calls)
    # The user accepts on the card: the dialog is accepted once and the page continues.
    done = approve(client, review[0]).json()["action"]
    assert done["status"] == "succeeded" and fake.accepted == [("confirm", None)]
    after = call(client, operation="snapshot")
    assert after["status"] == "ok" and "List deleted" in after["snapshot"]
    assert client.get("/api/browser/sessions/current").json()["session"]["dialog"] is None


def test_rejecting_a_dialog_review_dismisses_it(client, fake):
    dialog_page(client, fake, "Delete list")
    review = [a for a in client.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval"][0]
    reply = client.post(f"/api/browser/actions/{review['id']}/reject").json()["action"]
    assert reply["status"] == "rejected" and "Dismissed by you" in reply["message"]
    assert ("browser_handle_dialog", {"accept": False}) in fake.calls and fake.accepted == []
    assert "Your list (kept)" in call(client, operation="snapshot")["snapshot"]


def test_the_model_can_dismiss_but_never_accept_on_its_own(client, fake):
    dialog_page(client, fake, "Delete list")
    held = call(client, operation="dialog", accept=True)
    assert held["status"] == "approval_required" and fake.accepted == []
    # A site grant never covers accepting a dialog.
    session = client.get("/api/browser/sessions/current").json()["session"]
    client.post(f"/api/browser/sessions/{session['id']}/grants", json={"origin": "https://dialogs.example"})
    assert call(client, operation="dialog", accept=True)["status"] == "approval_required" and fake.accepted == []
    dismissed = call(client, operation="dialog", accept=False)
    assert dismissed["status"] == "ok" and "Your list (kept)" in dismissed["snapshot"]
    assert all(a["status"] != "pending_approval" for a in client.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog")


def test_prompt_text_is_reviewed_with_the_dialog(client, fake):
    dialog_page(client, fake, "Rename list")
    held = call(client, operation="dialog", accept=True, text="Groceries")
    assert held["status"] == "approval_required" and held["action"]["text"] == "Groceries"
    pending = [a for a in client.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval"]
    assert [a["text"] for a in pending] == ["Groceries"], "the newer choice replaces the automatic review"
    assert approve(client, pending[0]).json()["action"]["status"] == "succeeded"
    assert fake.accepted == [("prompt", "Groceries")] and "Groceries" in call(client, operation="snapshot")["snapshot"]


def test_a_dialog_that_closed_meanwhile_makes_the_review_stale(client, fake):
    dialog_page(client, fake, "Delete list")
    review = [a for a in client.get("/api/browser/sessions/current").json()["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval"][0]
    fake.dialog = None  # the page closed it itself
    assert approve(client, review).json()["action"]["status"] == "stale" and fake.accepted == []


def test_scroll_loads_more_and_reports_position_without_model_code(client, fake):
    page = opened(client, "https://feed.example/")
    assert page["snapshot"].count("article") == 2
    first = call(client, operation="scroll")
    assert first["status"] == "ok" and first["scroll"]["direction"] == "down"
    bottom = call(client, operation="scroll", direction="bottom")
    assert bottom["scroll"]["atEnd"] is True and bottom["snapshot"].count("article") > 2, "reaching the end loads more"
    top = call(client, operation="scroll", direction="top")
    assert top["scroll"]["atTop"] is True
    scripts = [args["function"] for name, args in fake.calls if name == "browser_evaluate"]
    from orbit.browser.gateway import _SCROLL_PAGE, _SCROLL_IN, _INTO_VIEW
    assert set(scripts) <= set(_SCROLL_PAGE.values()) | set(_SCROLL_IN.values()) | {_INTO_VIEW}, "only Orbit's fixed scripts run"
    into_view = call(client, operation="scroll", ref=ref(top["snapshot"], "Post 2"))
    assert into_view["scroll"]["direction"] == "into_view"
    assert client.post("/api/browser/tool", json={"operation": "scroll", "direction": "sideways"}, headers={"X-Test-User": "alice"}).status_code == 422
    assert call(client, operation="scroll", ref="e999")["status"] == "unknown_ref"


def test_hover_reveals_a_menu_without_approval(client, fake):
    page = opened(client, "https://menu.example/")
    hovered = call(client, operation="hover", ref=ref(page["snapshot"], "Products"), element="Products")
    assert hovered["status"] == "ok" and "Laptops" in hovered["snapshot"] and "Phones" in hovered["snapshot"]
    assert ("browser_hover", {"element": "Products", "target": ref(page["snapshot"], "Products")}) in fake.calls
    assert call(client, operation="hover", ref="e999")["status"] == "unknown_ref"


def test_screenshots_reach_the_model_only_after_the_user_allows_them(client, fake):
    opened(client)
    asked = call(client, operation="screenshot")
    assert asked["status"] == "permission_required" and "modelImage" not in asked
    session = client.get("/api/browser/sessions/current").json()["session"]
    assert session["screenshotRequested"] is True and session["modelScreenshots"] is False
    allowed = client.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True}).json()["session"]
    assert allowed["modelScreenshots"] is True and allowed["screenshotRequested"] is False
    shot = call(client, operation="screenshot")
    assert shot["status"] == "ok" and shot["modelImage"]["mimeType"] == "image/jpeg" and shot["modelImage"]["data"] and shot["untrustedData"] is True
    client.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": False})
    assert call(client, operation="screenshot")["status"] == "permission_required"
    # Other reads still never include an image.
    assert "modelImage" not in call(client, operation="snapshot") and "screenshot" not in call(client, operation="snapshot")


def test_no_screenshot_for_a_page_that_looked_like_instructions(client, fake):
    opened(client)
    session = client.get("/api/browser/sessions/current").json()["session"]
    client.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True})
    call(client, operation="navigate", url="https://evil.example/")
    shot = call(client, operation="screenshot")
    assert shot["status"] == "content_blocked" and "modelImage" not in shot


def test_screenshot_permission_is_per_session_and_owner(client, fake):
    opened(client)
    session = client.get("/api/browser/sessions/current").json()["session"]
    assert client.post(f"/api/browser/sessions/{uuid4()}/screenshots", json={"allow": True}).status_code == 404
    client.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True})
    call(client, operation="close"); call(client, operation="start"); call(client, operation="navigate", url="https://shop.example/")
    assert call(client, operation="screenshot")["status"] == "permission_required", "a new session starts without permission"


def test_operation_id_replay_and_reuse(client, fake):
    opened(client)
    operation = str(uuid4())
    first = call(client, operation="snapshot", operationId=operation)
    count = fake.count("browser_snapshot")
    assert call(client, operation="snapshot", operationId=operation) == first and fake.count("browser_snapshot") == count
    assert client.post("/api/browser/tool", json={"operation": "find", "text": "a", "operationId": operation}).status_code == 409
    page = call(client, operation="snapshot")
    click_id = str(uuid4())
    proposed = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add", operationId=click_id)
    replay = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add", operationId=click_id)
    assert replay["action"]["id"] == proposed["action"]["id"]


def test_session_limits_per_account_and_process(client, fake):
    assert call(client, "alice", operation="start")["status"] == "ok"
    again = call(client, "alice", operation="start")
    assert "already open" in again["message"]
    assert call(client, "bob", operation="start")["status"] == "ok"
    third = call(client, "carol", operation="start")
    assert third["status"] == "unavailable"


def test_busy_session_rejects_overlapping_calls(client, fake):
    opened(client)
    fake.delay["browser_snapshot"] = 0.6
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(call, client, operation="snapshot")
        time.sleep(0.2)
        second = pool.submit(call, client, operation="snapshot")
        statuses = {first.result()["status"], second.result()["status"]}
    assert statuses == {"ok", "session_busy"}


def test_close_expires_pending_actions_and_removes_files(client, fake):
    page = opened(client)
    action = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")["action"]
    session = sessions.MANAGER.get("alice")
    folder = session.folder
    assert folder.exists()
    client.post(f"/api/browser/sessions/{session.id}/close")
    assert not folder.exists() and sessions.MANAGER.get("alice") is None
    assert client.get(f"/api/browser/actions/{action['id']}").json()["action"]["status"] == "expired"
    assert call(client, operation="snapshot")["status"] == "no_session"


def test_account_isolation(client, fake):
    page = opened(client)
    action = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")["action"]
    assert client.get(f"/api/browser/actions/{action['id']}", headers={"X-Test-User": "bob"}).status_code == 404
    assert approve(client, action, user="bob").status_code == 404
    assert client.get("/api/browser/sessions/current", headers={"X-Test-User": "bob"}).json()["status"] == "none"
    assert fake.count("browser_click") == 0


def test_changed_playwright_schema_refuses_to_start(client, fake):
    fake.schemas["browser_click"] = {"type": "object", "properties": {"ref": {"type": "string"}}}
    result = call(client, operation="start")
    assert result["status"] == "unavailable" and "browser_click" in result["message"]
    assert sessions.MANAGER.get("alice") is None


def test_restart_recovery_marks_in_flight_actions_unknown(client, fake):
    page = opened(client)
    pending = call(client, operation="click", ref=ref(page["snapshot"], "Add to basket"), element="Add")["action"]
    with store.database() as db:
        db.execute("INSERT INTO browser_actions (uid,id,operation_id,request_hash,session_id,tool,url,digest,status,created_at,updated_at,expires_at) VALUES ('alice','running','op','h','s','click','https://shop.example/','d','executing',0,0,9999999999)")
    store.recover_after_restart()
    assert store.get("alice", pending["id"])["status"] == "expired"
    assert store.get("alice", "running")["status"] == "unknown"


def test_start_up_removes_orphaned_session_folders(tmp_path, monkeypatch):
    root = config.session_root()
    (root / "leftover").mkdir()
    with TestClient(app):
        pass
    assert not (root / "leftover").exists()


def test_test_allow_is_refused_outside_test_environment(monkeypatch):
    monkeypatch.setenv("ORBIT_BROWSER_TEST_ALLOW", "127.0.0.1:9")
    monkeypatch.delenv("ORBIT_ENV", raising=False)
    with pytest.raises(RuntimeError):
        config.test_allow()


# ---------- egress proxy ----------

class _Upstream(BaseHTTPRequestHandler):
    seen = []
    def do_GET(self):
        _Upstream.seen.append((self.path, self.headers.get("Connection"), self.headers.get("Proxy-Authorization")))
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *args): pass


def _raw(port, payload):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        conn.sendall(payload)
        data = b""
        while chunk := conn.recv(4096):
            data += chunk
        return data


def test_proxy_blocks_private_addresses_ports_and_local_names():
    async def run():
        async def resolver(host, port):
            return {"public.example": ["93.184.215.14"], "private.example": ["10.0.0.5"], "mixed.example": ["93.184.215.14", "127.0.0.1"]}[host]
        proxy = EgressProxy(resolver=resolver)
        assert await proxy.authorize("public.example", 443) == "93.184.215.14"
        for host, port in [("private.example", 443), ("mixed.example", 443), ("localhost", 80), ("printer.local", 443), ("public.example", 8443), ("127.0.0.1", 80), ("169.254.169.254", 80), ("[::1]", 443)]:
            assert await proxy.authorize(host, port) is None, (host, port)
        assert {entry["reason"] for entry in proxy.blocks} >= {"private_address", "local_name", "port"}
    asyncio.run(run())


def test_proxy_connects_to_the_validated_address_against_dns_rebinding():
    async def run():
        answers = iter([["93.184.215.14"], ["127.0.0.1"]])
        async def rebinding(host, port):
            return next(answers)
        proxy = EgressProxy(resolver=rebinding)
        assert await proxy.authorize("rebind.example", 443) == "93.184.215.14"
        assert await proxy.authorize("rebind.example", 443) is None, "a later private answer is still refused"
    asyncio.run(run())


def test_proxy_forwards_plain_http_with_one_request_per_connection_and_denies_connect_to_private():
    upstream = HTTPServer(("127.0.0.1", 0), _Upstream); port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    _Upstream.seen.clear()
    holder = {}
    ready = threading.Event()

    def serve():
        loop = asyncio.new_event_loop(); holder["loop"] = loop
        async def resolver(host, p): return ["127.0.0.1"]
        proxy = loop.run_until_complete(EgressProxy(resolver=resolver, allow=("fixture.test", port)).start())
        holder["proxy"] = proxy; ready.set(); loop.run_forever()
    threading.Thread(target=serve, daemon=True).start(); ready.wait(5)
    proxy = holder["proxy"]
    try:
        response = _raw(proxy.port, f"GET http://fixture.test:{port}/hello?x=1 HTTP/1.1\r\nHost: fixture.test:{port}\r\nProxy-Authorization: secret\r\nConnection: keep-alive\r\n\r\n".encode())
        assert response.startswith(b"HTTP/1.0 200") or response.startswith(b"HTTP/1.1 200")
        assert _Upstream.seen[-1] == ("/hello?x=1", "close", None)
        denied = _raw(proxy.port, b"CONNECT 10.0.0.1:443 HTTP/1.1\r\nHost: 10.0.0.1:443\r\n\r\n")
        assert denied.startswith(b"HTTP/1.1 403")
        denied = _raw(proxy.port, f"GET http://127.0.0.1:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert denied.startswith(b"HTTP/1.1 403") and len(_Upstream.seen) == 1
    finally:
        holder["loop"].call_soon_threadsafe(holder["loop"].stop)
        upstream.shutdown()


# ---------- real Playwright MCP (opt-in) ----------

REAL = os.getenv("ORBIT_TEST_PLAYWRIGHT") == "1" and shutil.which("npx") is not None


@pytest.mark.playwright
@pytest.mark.skipif(not REAL, reason="Set ORBIT_TEST_PLAYWRIGHT=1 with Node.js and Chrome installed.")
def test_real_playwright_click_after_approval_and_private_redirect_blocked(monkeypatch):
    hits = {"private": 0}

    class Private(BaseHTTPRequestHandler):
        def do_GET(self):
            hits["private"] += 1; self.send_response(200); self.end_headers(); self.wfile.write(b"internal")
        def log_message(self, *args): pass
    private = HTTPServer(("127.0.0.1", 0), Private)

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{private.server_address[1]}/"); self.end_headers(); return
            body = b"<!doctype html><title>Fixture</title><h1>Home</h1><button onclick=\"document.querySelector('h1').textContent='Clicked'\">Press me</button>"
            self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers(); self.wfile.write(body)
        def log_message(self, *args): pass
    site = HTTPServer(("127.0.0.1", 0), Site)
    for server in (site, private):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{site.server_address[1]}"
    monkeypatch.setenv("ORBIT_ENV", "test"); monkeypatch.setenv("ORBIT_BROWSER_TEST_ALLOW", f"127.0.0.1:{site.server_address[1]}")
    real_validate = gateway.validate_navigation
    monkeypatch.setattr(gateway, "validate_navigation", lambda url: url if url.startswith(base) else real_validate(url))
    gateway._replays.clear()
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="t@example.invalid", emailVerified=True)
    try:
        with TestClient(app) as client:
            page = opened(client, base + "/")
            assert page["status"] == "ok" and page["title"] == "Fixture"
            action = call(client, operation="click", ref=ref(page["snapshot"], "Press me"), element="Press me")["action"]
            assert approve(client, action).json()["action"]["status"] == "succeeded"
            assert 'heading "Clicked"' in call(client, operation="snapshot")["snapshot"]
            blocked = call(client, operation="navigate", url=base + "/redirect")
            assert blocked["status"] == "url_blocked" and hits["private"] == 0
            folder = sessions.MANAGER.get("alice").folder
        assert not folder.exists()
    finally:
        app.dependency_overrides.clear()
        site.shutdown(); private.shutdown()
