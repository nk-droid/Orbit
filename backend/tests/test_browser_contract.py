"""Generates or verifies shared/fixtures/browser-automation-contract.json.

Run with ORBIT_UPDATE_FIXTURES=1 to rewrite the fixture after an intended API change.
"""
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from orbit.accounts import Account, current_account
from orbit.browser import gateway, sessions
from orbit.main import app
from browser_fake import FakeBrowser

PATH = Path(__file__).resolve().parents[2] / "shared/fixtures/browser-automation-contract.json"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def normalise(value, ids):
    if isinstance(value, dict):
        return {k: (1795000000.0 if k in ("at", "createdAt", "updatedAt", "expiresAt", "idleExpiresAt", "startedAt") and isinstance(v, (int, float))
                    else "0" * 64 if k == "digest" else normalise(v, ids)) for k, v in value.items()}
    if isinstance(value, list):
        return [normalise(v, ids) for v in value]
    if isinstance(value, str):
        return UUID.sub(lambda m: ids.setdefault(m.group(0), f"00000000-0000-4000-8000-{len(ids) + 1:012d}"), value)
    return value


def scenario(monkeypatch):
    fake = FakeBrowser()
    monkeypatch.setattr(sessions, "CONNECTOR", fake.connector)
    gateway._replays.clear()
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="t@example.invalid", emailVerified=True)
    steps = []
    try:
        with TestClient(app) as client:
            def tool(name, **body):
                body.setdefault("operationId", str(uuid4()))
                steps.append({"name": name, "request": {"method": "POST", "path": "/api/browser/tool", "body": {k: v for k, v in body.items() if k != "operationId"}},
                              "response": client.post("/api/browser/tool", json=body).json()})
                return steps[-1]["response"]

            def get(name, path):
                steps.append({"name": name, "request": {"method": "GET", "path": path}, "response": client.get(path).json()})
                return steps[-1]["response"]

            tool("start", operation="start")
            page = tool("navigate", operation="navigate", url="https://shop.example/")
            button = next(l.split("[ref=")[1].split("]")[0] for l in page["snapshot"].splitlines() if "Add to basket" in l)
            password = next(l.split("[ref=")[1].split("]")[0] for l in page["snapshot"].splitlines() if "Password" in l)
            tool("find", operation="find", text="basket")
            tool("sensitive_field", operation="type", ref=password, element="Password", text="secret")
            tool("url_blocked", operation="navigate", url="http://127.0.0.1:8000/")
            proposed = tool("approval_required", operation="click", ref=button, element="Add to basket")
            get("current_with_pending", "/api/browser/sessions/current")
            action = proposed["action"]
            steps.append({"name": "approved", "request": {"method": "POST", "path": f"/api/browser/actions/{action['id']}/approve", "body": {"digest": "<digest>"}},
                          "response": client.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": action["digest"]}).json()})
            get("current_after", "/api/browser/sessions/current")
            # A confirmation dialog the user answers on the card, then scroll, hover and the screenshot permission.
            dialogs = tool("navigate_dialogs", operation="navigate", url="https://dialogs.example/")
            delete = next(l.split("[ref=")[1].split("]")[0] for l in dialogs["snapshot"].splitlines() if "Delete list" in l)
            click = tool("dialog_click", operation="click", ref=delete, element="Delete list")["action"]
            client.post(f"/api/browser/actions/{click['id']}/approve", json={"digest": click["digest"]})
            tool("dialog_open", operation="snapshot")
            review = next(a for a in get("current_with_dialog", "/api/browser/sessions/current")["actions"] if a["tool"] == "dialog" and a["status"] == "pending_approval")
            steps.append({"name": "dialog_dismissed", "request": {"method": "POST", "path": f"/api/browser/actions/{review['id']}/reject"},
                          "response": client.post(f"/api/browser/actions/{review['id']}/reject").json()})
            tool("navigate_feed", operation="navigate", url="https://feed.example/")
            tool("scroll", operation="scroll", direction="bottom")
            menu = tool("navigate_menu", operation="navigate", url="https://menu.example/")
            products = next(l.split("[ref=")[1].split("]")[0] for l in menu["snapshot"].splitlines() if "Products" in l)
            tool("hover", operation="hover", ref=products, element="Products")
            tool("screenshot_permission_required", operation="screenshot")
            session = get("current_screenshot_requested", "/api/browser/sessions/current")["session"]
            steps.append({"name": "screenshots_allowed", "request": {"method": "POST", "path": f"/api/browser/sessions/{session['id']}/screenshots", "body": {"allow": True}},
                          "response": client.post(f"/api/browser/sessions/{session['id']}/screenshots", json={"allow": True}).json()})
            tool("screenshot", operation="screenshot")
            tool("close", operation="close")
            get("current_closed", "/api/browser/sessions/current")
    finally:
        app.dependency_overrides.clear()
    ids = {}
    return {"description": "Recorded by backend/tests/test_browser_contract.py from the fake Playwright server. IDs, digests and times are normalised.",
            "steps": normalise(steps, ids)}


def test_contract_fixture_matches_backend(monkeypatch):
    value = scenario(monkeypatch)
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1" or not PATH.exists():
        PATH.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
    assert json.loads(PATH.read_text()) == json.loads(json.dumps(value)), "Browser API changed: review it, then run with ORBIT_UPDATE_FIXTURES=1"
