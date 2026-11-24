"""Google Maps backend: caps, location privacy, limits, attribution and the schema check, against a fake mapstools server."""
import logging
import sqlite3
import time
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from orbit.accounts import Account, current_account
from orbit.main import app
from orbit.maps import client as maps_client, limits, shape
from fake_mcp import Fake, sample

def results(**extra):
    return {"search_places": sample("search_places"), "compute_routes": sample("compute_routes"), "search_along_route": sample("search_along_route"), "lookup_weather": sample("lookup_weather"), **extra}
@pytest.fixture
def maps(monkeypatch, tmp_path):
    monkeypatch.setenv("ORBIT_MAPS_API_KEY", "test-key-never-sent-to-clients")
    monkeypatch.setenv("ORBIT_DB_PATH", str(tmp_path / "orbit.sqlite3"))
    maps_client.reset_cache()
    state = {"fake": Fake("mapstools", results()), "uid": "alice"}
    monkeypatch.setattr(maps_client, "session", lambda: state["fake"].session())
    app.dependency_overrides[current_account] = lambda: Account(uid=state["uid"], email="a@example.invalid", emailVerified=True)
    with TestClient(app) as client: yield client, state
    app.dependency_overrides.clear()
def ask(client, operation, params=None, near=None, **extra):
    body = {"operation": operation, "operationId": str(uuid4()), "params": params or {}, **({"nearMe": near} if near else {}), **extra}
    return client.post("/api/maps/tool", json=body)

def test_places_default_page_size_extended_details_only_on_request_and_attribution(maps):
    client, state = maps
    value = ask(client, "places", {"query": "quiet cafe in Bengaluru"}).json()
    args = state["fake"].calls[-1][1]
    assert args["pageSize"] == 5 and "includeExtendedDetails" not in args and "locationBias" not in args
    card = value["card"]
    assert [p["name"] for p in card["places"]] == ["Blue Door Coffee", "Paper Moon"] or all(p["name"] for p in card["places"])
    assert card["places"][0]["placeUrl"].startswith("https://www.google.com/maps") and card["sources"][0]["title"] == "Google Maps"
    assert card["summary"].count("[0]") == 1 and value["disclosure"] == "From Google Maps" and value["untrustedData"] is True
    ask(client, "places", {"query": "cafes", "pageSize": 10, "details": True})
    assert state["fake"].calls[-1][1]["pageSize"] == 10 and state["fake"].calls[-1][1]["includeExtendedDetails"] is True
    assert ask(client, "places", {"query": "cafes", "pageSize": 11}).status_code == 422

def test_the_api_key_stays_on_the_server_and_missing_key_is_not_configured(maps, monkeypatch):
    client, state = maps
    assert "test-key" not in ask(client, "places", {"query": "x"}).text
    monkeypatch.delenv("ORBIT_MAPS_API_KEY")
    reply = ask(client, "places", {"query": "x"})
    assert reply.status_code == 503 and reply.json()["detail"]["code"] == "not_configured"  # W12
    assert client.get("/api/workspace/status").status_code == 200  # Workspace is unaffected
    assert not any(c for c in state["fake"].calls[1:])

def test_nearby_requests_round_location_and_never_store_or_log_it(maps, caplog, tmp_path):
    client, state = maps
    caplog.set_level(logging.DEBUG)
    reply = ask(client, "places", {"query": "coffee", "near": True}, near={"lat": 12.971599, "lng": 77.594566})
    center = state["fake"].calls[-1][1]["locationBias"]["circle"]["center"]
    assert center == {"latitude": 12.97, "longitude": 77.59}
    ask(client, "weather", {"kinds": ["WEATHER"]}, near={"lat": 12.971599, "lng": 77.594566})
    ask(client, "route", {"origin": "here", "destination": "Airport"}, near={"lat": 12.971599, "lng": 77.594566})
    haystack = "\n".join(r.getMessage() for r in caplog.records) + reply.text
    for raw in ("12.971599", "77.594566", "12.9715", "77.5945"): assert raw not in haystack
    database = (tmp_path / "orbit.sqlite3").read_bytes()
    for raw in (b"12.97", b"77.59", b"12.971599"): assert raw not in database
    # Asking for something nearby without a location asks for an area.
    reply = ask(client, "places", {"query": "coffee", "near": True})
    assert reply.status_code == 422 and reply.json()["detail"]["code"] == "needs_area"  # W9
    assert ask(client, "route", {"origin": "here", "destination": "Airport"}).json()["detail"]["code"] == "needs_area"

def test_traffic_only_when_asked_and_directions_link_is_a_maps_url(maps):
    client, state = maps
    value = ask(client, "route", {"origin": "Indiranagar", "destination": "Kempegowda Airport", "mode": "DRIVE", "arriveAt": "2026-11-20T08:00:00+05:30"}).json()
    args = state["fake"].calls[-1][1]
    assert "routingPreference" not in args and args["arrivalTime"] == "2026-11-20T08:00:00+05:30" and "departureTime" not in args
    card = value["card"]
    assert card["duration"] == "31 min" and card["distance"] == "18.4 km" and card["trafficAware"] is False and card["sources"][0]["title"] == "Google Maps"
    assert shape.maps_url(card["openUrl"]) and "retrievalToken" not in card
    ask(client, "route", {"origin": "A", "destination": "B", "traffic": True})
    assert state["fake"].calls[-1][1]["routingPreference"] == "ROUTING_PREFERENCE_TRAFFIC_AWARE_OPTIMAL"
    assert ask(client, "route", {"origin": "A", "destination": "B", "departAt": "2026-11-20T08:00:00+05:30", "arriveAt": "2026-11-20T09:00:00+05:30"}).status_code == 422
    assert ask(client, "route", {"origin": "A", "destination": "B", "stops": ["1", "2", "3", "4", "5", "6"]}).status_code == 422

def test_a_recent_route_token_is_reused_and_an_old_one_is_not(maps, monkeypatch):
    client, state = maps
    ask(client, "route", {"origin": "Home", "destination": "Pune"})
    ask(client, "along_route", {"query": "petrol", "origin": "Home", "destination": "Pune"})
    args = state["fake"].calls[-1][1]
    assert args["retrievalToken"] == "route-token-1" and "routeEndpoints" not in args
    real = time.time; monkeypatch.setattr("orbit.maps.api.time.time", lambda: real() + 700)
    ask(client, "along_route", {"query": "petrol", "origin": "Home", "destination": "Pune"})
    assert "retrievalToken" not in state["fake"].calls[-1][1] and "routeEndpoints" in state["fake"].calls[-1][1]
    ask(client, "along_route", {"query": "petrol", "origin": "Other", "destination": "Place"})
    assert "routeEndpoints" in state["fake"].calls[-1][1]
    assert ask(client, "along_route", {"query": "petrol"}).status_code == 422

def test_weather_asks_google_only_for_the_requested_kinds(maps):
    client, state = maps
    value = ask(client, "weather", {"place": "Pune", "kinds": ["AIR_QUALITY"]}).json()
    args = state["fake"].calls[-1][1]
    assert args["capabilities"] == ["AIR_QUALITY"] and args["location"] == {"address": "Pune"}
    assert value["card"]["kind"] == "weather" and value["card"]["facts"]
    assert ask(client, "weather", {"place": "Pune", "kinds": []}).status_code == 422
    assert ask(client, "weather", {"place": "Pune", "kinds": ["WIND"]}).status_code == 422
    assert ask(client, "weather", {"kinds": ["WEATHER"]}).json()["detail"]["code"] == "needs_area"

def test_rate_limit_per_account_per_hour_and_day(maps):
    client, state = maps
    for _ in range(60): assert ask(client, "places", {"query": "x"}).status_code == 200
    reply = ask(client, "places", {"query": "x"})
    assert reply.status_code == 429 and reply.json()["detail"]["code"] == "rate_limited"  # W10
    assert len(state["fake"].calls) == 60
    state["uid"] = "bob"; assert ask(client, "places", {"query": "x"}).status_code == 200  # another account is unaffected
    real = time.time; limits.clock = lambda: real() + 3700
    try: state["uid"] = "alice"; assert ask(client, "places", {"query": "x"}).status_code == 200  # the hour passed
    finally: limits.clock = lambda: time.time()

def test_snake_case_and_camel_case_schemas_both_work(monkeypatch, maps):
    client, state = maps
    state["fake"] = Fake("mapstools", results(), snake_case=True); maps_client.reset_cache()
    ask(client, "places", {"query": "coffee", "near": True}, near={"lat": 1.234, "lng": 5.678})
    args = state["fake"].calls[-1][1]
    assert args["text_query"] == "coffee" and args["location_bias"]["circle"]["center"] == {"latitude": 1.23, "longitude": 5.68} and args["circle" if False else "page_size"] == 5
    ask(client, "weather", {"place": "Pune", "kinds": ["WEATHER"]}); assert state["fake"].calls[-1][1]["location"] == {"address": "Pune"} and state["fake"].calls[-1][1]["capabilities"] == ["WEATHER"]

def test_missing_tool_or_changed_schema_is_unsupported_once_recorded(maps, monkeypatch):
    client, state = maps
    state["fake"] = Fake("mapstools", results(), drop=("search_places",)); maps_client.reset_cache()
    reply = ask(client, "places", {"query": "x"})
    assert reply.status_code == 502 and reply.json()["detail"]["code"] == "unsupported"
    assert ask(client, "route", {"origin": "A", "destination": "B"}).status_code == 200  # other tools still work
    # A live schema that no longer accepts Orbit's fields can't be called, recorded or not.
    state["fake"] = Fake("mapstools", results(), alter={"search_places": lambda s: {**s, "required": ["somethingNew"], "properties": {**s["properties"], "somethingNew": {"type": "string"}}}}); maps_client.reset_cache()
    assert ask(client, "places", {"query": "x"}).json()["detail"]["code"] == "unsupported"
    # With a recorded fixture, any hash change is refused even when the arguments still validate.
    monkeypatch.setitem(maps_client.FIXTURE, "recorded", True)
    state["fake"] = Fake("mapstools", results(), alter={"search_places": lambda s: {**s, "description": "changed"}}); maps_client.reset_cache()
    assert ask(client, "places", {"query": "x"}).json()["detail"]["code"] == "unsupported"

def test_requests_need_an_orbit_account_and_reject_unknown_fields(maps):
    client, _ = maps
    app.dependency_overrides.clear()
    assert client.post("/api/maps/tool", json={"operation": "places", "params": {"query": "x"}}).status_code == 401
    app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="a@example.invalid", emailVerified=True)
    assert ask(client, "places", {"query": "x", "apiKey": "nope"}).status_code == 422
    assert ask(client, "open", {"placeUrl": "https://www.google.com/maps"}).status_code == 422
    assert client.post("/api/maps/tool", json={"operation": "places", "params": {"query": "x"}, "extra": 1}).status_code == 422
    assert maps_client.ALLOWED == {"search_places", "compute_routes", "search_along_route", "lookup_weather", "resolve_names", "resolve_maps_urls"}

@settings(max_examples=300, deadline=None)
@given(st.floats(-90, 90, allow_nan=False), st.floats(-180, 180, allow_nan=False))
def test_location_is_never_more_precise_than_two_decimals(lat, lng):
    a, b = shape.round_location(lat, lng)
    assert abs(a - lat) <= 0.005 + 1e-9 and abs(b - lng) <= 0.005 + 1e-9
    assert round(a, 2) == a and round(b, 2) == b and "." not in f"{a:.2f}".split(".")[1][2:]

@settings(max_examples=400, deadline=None)
@given(st.one_of(st.text(max_size=80), st.builds(lambda host, path, scheme: f"{scheme}://{host}{path}", st.sampled_from(["www.google.com", "maps.google.com", "maps.app.goo.gl", "evil.example", "www.google.com.evil.example", "google.com@evil.example", "xn--google.com", "www.google.com:8080"]), st.sampled_from(["", "/", "/maps", "/maps/place/x", "/search?q=x", "/maps@x", "/mapsx"]), st.sampled_from(["https", "http", "javascript", "data", "ftp"]))))
def test_only_https_google_maps_urls_pass(value):
    ok = shape.maps_url(value)
    if ok:
        from urllib.parse import urlsplit
        parts = urlsplit(value)
        assert parts.scheme == "https" and parts.hostname in ("www.google.com", "google.com", "maps.google.com", "maps.app.goo.gl") and parts.username is None and parts.port in (None, 443)
        if parts.hostname in ("www.google.com", "google.com"): assert parts.path == "/maps" or parts.path.startswith("/maps/")
def test_known_maps_urls():
    assert shape.maps_url("https://www.google.com/maps/place/?q=place_id:X") and shape.maps_url("https://maps.app.goo.gl/abc") and shape.maps_url("https://maps.google.com/?q=1")
    for bad in ("http://www.google.com/maps", "https://www.google.com/search?q=maps", "https://www.google.com.evil.example/maps", "https://evil.example/maps", "javascript:alert(1)", "https://user@www.google.com/maps", None, 5): assert shape.maps_url(bad) is None
def test_weather_card_reads_the_live_shape_as_plain_facts(maps):
    """lookup_weather sample is a live recording (24 Nov 2026): labels are words, values carry units, no raw key paths."""
    client, _ = maps
    card = ask(client, "weather", {"place": "Bengaluru", "kinds": ["WEATHER", "AIR_QUALITY"]}).json()["card"]
    facts = {row["label"]: row["value"] for row in card["facts"]}
    assert facts["Temperature"] == "21.9 °C" and facts["Conditions"] == "Cloudy" and facts["Humidity"] == "89%"
    assert facts["Wind"].startswith("11 km/h from the east") and facts["Universal AQI"].startswith("45 · Moderate")
    assert card["summary"].startswith("Cloudy, 21.9 °C")
    assert not any(label.startswith("weather ") or "millibars" in label for label in facts)
def test_weather_without_known_fields_falls_back_to_generic_facts():
    card = shape.weather({"somethingNew": {"valueA": 1}}, ["WEATHER"])
    assert card["facts"] == [{"label": "something new value a", "value": "1"}]
def test_place_summaries_drop_markdown_but_keep_citations():
    """Live search_places summaries (24 Nov 2026) look like '**Paper & Pie** [0] (4.2★)'."""
    card = shape.places({"summary": "**Paper & Pie** [0] (4.2★). __Third Wave__ [1].", "places": [{"id": "A"}, {"id": "B"}]})
    assert card["summary"] == "Paper & Pie [0] (4.2★). Third Wave [1]."
    assert [row["name"] for row in card["places"]] == ["Paper & Pie", "Third Wave"]
