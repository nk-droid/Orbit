"""Generates or verifies shared/fixtures/workflow-contract.json, the responses every client's workflow cards replay.

Run with ORBIT_UPDATE_FIXTURES=1 to rewrite the fixture after an intended API change.
"""
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from orbit.accounts import Account, current_account
from orbit.browser import gateway, scope as browser_scope, sessions
from orbit.main import app
from browser_fake import FakeBrowser
from test_browser_contract import UUID
from orbit.workflows import engine
from test_workflows import browse, record_form_session

PATH = Path(__file__).resolve().parents[2] / "shared/fixtures/workflow-contract.json"
TIMES = {"at", "createdAt", "updatedAt", "expiresAt", "created_at", "idleExpiresAt", "startedAt"}


def normalise(value, ids):
    if isinstance(value, dict):
        return {k: (1795000000.0 if k in TIMES and isinstance(v, (int, float)) else "0" * 64 if k == "digest" else normalise(v, ids)) for k, v in value.items()}
    if isinstance(value, list):
        return [normalise(v, ids) for v in value]
    if isinstance(value, str):
        return UUID.sub(lambda m: ids.setdefault(m.group(0), f"00000000-0000-4000-8000-{len(ids) + 1:012d}"), value)
    return value


def scenario(monkeypatch):
    fake = FakeBrowser()
    monkeypatch.setattr(sessions, "CONNECTOR", fake.connector)
    monkeypatch.setenv("ORBIT_DATA_KEY", Fernet.generate_key().decode())
    gateway._replays.clear(); browser_scope.ACTIVE.clear(); browser_scope.PRIVATE.clear()
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="t@example.invalid", emailVerified=True)
    steps = []
    try:
        with TestClient(app) as client:
            def call(name, method, path, body=None, shown=None):
                response = client.post(path, json=body or {}) if method == "POST" else client.get(path)
                request = {"method": method, "path": path, **({"body": shown if shown is not None else body} if method == "POST" else {})}
                steps.append({"name": name, "request": request, "status": response.status_code, "response": response.json()})
                return response.json()

            record_form_session(client, fake)
            draft = call("draft_from_session", "POST", "/api/workflows/drafts", {"name": "Apply to form"})
            call("model_cannot_unmark", "POST", f"/api/workflows/drafts/{draft['id']}/changes", {"expectedRevision": 1, "changes": [{"op": "unmark_consequential", "stepId": "s3"}]})
            card = call("draft_card", "GET", f"/api/workflows/drafts/{draft['id']}")
            call("save", "POST", f"/api/workflows/drafts/{draft['id']}/save", {"digest": card["digest"]}, {"digest": "<digest>"})
            call("list", "GET", "/api/workflows")
            browse(client, operation="close")
            run = call("run_waiting_batch", "POST", "/api/workflows/runs/start", {"workflow": "apply to form", "params": {}, "timezone": "UTC"})["run"]
            batch = call("batch", "GET", f"/api/browser/batches/{run['waiting']['batch']}")
            call("batch_approved", "POST", f"/api/browser/batches/{batch['id']}/approve", {"digest": batch["digest"]}, {"digest": "<digest>"})
            client.portal.call(engine.advance, "alice", run["id"])
            waiting = call("run_waiting_submit", "GET", f"/api/workflows/runs/{run['id']}")
            call("submit_action", "GET", f"/api/browser/actions/{waiting['waiting']['actions'][0]}")
            call("answer_private_refused", "POST", f"/api/workflows/runs/{run['id']}/answer", {"param": "email", "value": "x@y.example"})
            call("cancelled", "POST", f"/api/workflows/runs/{waiting['id']}/cancel")
    finally:
        app.dependency_overrides.clear()
    ids = {}
    return {"description": "Recorded by backend/tests/test_workflow_contract.py from the fake Playwright server. IDs, digests and times are normalised.",
            "steps": normalise(steps, ids)}


def test_contract_fixture_matches_backend(monkeypatch):
    value = scenario(monkeypatch)
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1" or not PATH.exists():
        PATH.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
    assert json.loads(PATH.read_text()) == json.loads(json.dumps(value)), "Workflow API changed: review it, then run with ORBIT_UPDATE_FIXTURES=1"
    for step in value["steps"]:
        text = json.dumps(step)
        if step["name"] in ("batch", "batch_approved"):
            continue  # card-only: the owner reviews exactly what will be typed
        assert "Alice Example" not in text and "alice@example.org" not in text, f"{step['name']} carries a private value"
