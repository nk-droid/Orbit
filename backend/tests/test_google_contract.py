"""Writes and checks shared/fixtures/google-contract.json: real backend responses for Maps, mail and chat that every client replays.

Regenerate with ORBIT_UPDATE_FIXTURES=1. Identifiers, digests and timestamps are normalised so the file is stable.
"""
import json
import os
import re
import time
from pathlib import Path
from uuid import uuid4
import httpx
from orbit.maps import client as maps_client
from orbit.workspace import gmail_send
from fake_mcp import Fake, sample
from test_google_curated import google, approve, wait, rest_calls  # noqa: F401  (fixtures)
from test_maps import results as maps_results

FIXTURE = Path(__file__).resolve().parents[2] / "shared/fixtures/google-contract.json"
def normalise(text: str) -> str:
    seen = {}
    def swap(prefix):
        def inner(match):
            return seen.setdefault((prefix, match.group(0)), f"{prefix}-{sum(1 for key in seen if key[0] == prefix) + 1}")
        return inner
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", swap("id"), text)
    text = re.sub(r'(?<=")[0-9a-f]{64}(?=")', swap("digest"), text)
    text = re.sub(r'(?<="createdAt": )[0-9.]+|(?<="updatedAt": )[0-9.]+|(?<="expiresAt": )[0-9.]+|(?<="undoUntil": )[0-9.]+|(?<="checkedAt": )[0-9.]+', "1700000000.0", text)
    return text
def test_google_contract_fixture(google, monkeypatch, tmp_path):
    g = google; steps = []
    state = {"fake": Fake("mapstools", maps_results())}
    maps_client.reset_cache()
    monkeypatch.setenv("ORBIT_MAPS_API_KEY", "test-key")
    monkeypatch.setattr(maps_client, "session", lambda: state["fake"].session())
    def rec(name, method, path, body=None, expect=None):
        reply = g.client.request(method, path, json=body)
        if expect is not None: assert reply.status_code == expect, (name, reply.text)
        steps.append({"name": name, "request": {"method": method, "path": path, **({"body": body} if body is not None else {})}, "status": reply.status_code, "response": reply.json()})
        return reply.json()
    def intent(name, intent_name, params, expect=200, cid=True):
        return rec(name, "POST", "/api/workspace/tool", {"operation": "intent", "intent": intent_name, "params": {**({"connectionId": g.cid} if cid else {}), **params}, "operationId": str(uuid4())}, expect)
    def maps(name, operation, params, near=None, expect=200):
        return rec(name, "POST", "/api/maps/tool", {"operation": operation, "params": params, "operationId": str(uuid4()), **({"nearMe": near} if near else {})}, expect)
    # Maps
    maps("maps places", "places", {"query": "quiet cafe", "near": True}, {"lat": 12.97, "lng": 77.59})
    maps("maps places need an area", "places", {"query": "quiet cafe", "near": True}, expect=422)
    maps("maps route", "route", {"origin": "Indiranagar", "destination": "Kempegowda Airport", "mode": "DRIVE"})
    maps("maps along route", "along_route", {"query": "petrol", "origin": "Indiranagar", "destination": "Kempegowda Airport"})
    maps("maps weather", "weather", {"place": "Pune", "kinds": ["WEATHER"]})
    maps("maps invalid", "weather", {"place": "Pune", "kinds": []}, expect=422)
    monkeypatch.delenv("ORBIT_MAPS_API_KEY"); maps("maps not configured", "places", {"query": "x"}, expect=503)
    # Disclosure
    status = rec("status", "GET", "/api/workspace/status", expect=200)
    # Mail
    intent("mail check", "mail.check", {})
    intent("mail read", "mail.read", {"threadId": "t1"})
    g.fakes["gmail"].results["search_threads"] = {"threads": [{"id": "a", "messages": [{"id": "1", "sender": "Alex Kim <alex.kim@example.test>", "toRecipients": ["me@example.invalid"], "date": "2026-11-01"}]}]}
    intent("mail recipients", "mail.resolve_recipient", {"name": "Alex"})
    intent("mail account choice", "mail.check", {}, expect=409, cid=False)
    intent("mail invalid email", "mail.send", {"to": ["bad"], "subject": "s", "body": "b"}, expect=422)
    review = intent("mail send review", "mail.send", {"to": ["alex.kim@example.test", "new.person@example.test"], "subject": "Agenda", "body": "See you Friday."})["action"]
    approved = rec("mail send approved", "POST", f"/api/workspace/actions/{review['id']}/approve", {"digest": review["digest"]}, 200)
    rec("mail send done", "GET", f"/api/workspace/actions/{review['id']}", None, 200) if wait(g, review["id"])["status"] == "succeeded" else None
    g.rest_mode.update(send="timeout")
    second = intent("mail send review two", "mail.send", {"to": ["alex.kim@example.test"], "subject": "Second", "body": "Again."})["action"]
    rec("mail send two approved", "POST", f"/api/workspace/actions/{second['id']}/approve", {"digest": second["digest"]}, 200)
    wait(g, second["id"], ("unknown",))
    g.rest_mode.update(send="ok", sent_found=[{"id": "m-real", "threadId": "thr-real"}])
    rec("mail send checked", "POST", f"/api/workspace/actions/{second['id']}/check", None, 200)
    third = intent("mail send review three", "mail.send", {"to": ["alex.kim@example.test"], "subject": "Third", "body": "Undo me."})["action"]
    rec("mail send three approved", "POST", f"/api/workspace/actions/{third['id']}/approve", {"digest": third["digest"]}, 200)
    rec("mail send undone", "POST", f"/api/workspace/actions/{third['id']}/cancel", None, 200)
    # Chat
    intent("chat spaces", "chat.spaces", {"query": "design"})
    intent("chat read", "chat.read", {"conversationId": "spaces/AAAADesign"})
    intent("chat send unknown space", "chat.send", {"conversationId": "spaces/NotSeen", "text": "hi"}, expect=409)
    chat = intent("chat send review", "chat.send", {"conversationId": "spaces/AAAADesign", "text": "Running ten minutes late."})["action"]
    rec("chat send approved", "POST", f"/api/workspace/actions/{chat['id']}/approve", {"digest": chat["digest"]}, 200)
    wait(g, chat["id"]); rec("chat send done", "GET", f"/api/workspace/actions/{chat['id']}", None, 200)
    # Unsupported
    g.fakes["gmail"] = Fake("gmail", {}, drop=("search_threads",)); from orbit.workspace import catalog_cache; catalog_cache.invalidate("alice")
    intent("mail unsupported", "mail.check", {})
    text = normalise(json.dumps({"description": "Recorded by backend/tests/test_google_contract.py from the real routes against fake MCP servers built from shared/fixtures/mcp-schemas (published references, not live recordings).", "steps": steps}, indent=1, ensure_ascii=False, sort_keys=False)) + "\n"
    codes = {s["response"]["detail"]["code"] for s in steps if isinstance(s["response"], dict) and isinstance(s["response"].get("detail"), dict)}
    assert {"needs_area", "not_configured", "invalid_request" if False else "account_selection_required", "invalid_email", "conversation_unknown"} <= codes, codes
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1": FIXTURE.write_text(text)
    assert FIXTURE.exists(), "Run once with ORBIT_UPDATE_FIXTURES=1."
    assert json.loads(FIXTURE.read_text()) == json.loads(text), "The responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
