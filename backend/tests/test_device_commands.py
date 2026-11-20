"""Device-targeted commands: send from one device, lease and report on another, with ownership, expiry and idempotency."""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from orbit.main import app
from orbit.tasks import store
from task_helpers import Clock, Device, install_identity

CHART = {"kind": "chart", "title": "Sales", "body": "", "chart": {"type": "bar", "dataKind": "provided", "labels": ["Mon"], "series": [{"name": "Sales", "values": [3]}]}}

@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store, "clock", clock)
    return clock

@pytest.fixture
def client(clock):
    install_identity()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()

@pytest.fixture
def phone(client): return Device(client, platform="android", name="Android Pixel")

@pytest.fixture
def mac(client): return Device(client, platform="macos", name="Mac (Studio)")

def send(device, target="mac", action="show_card", args=None, operation=None):
    return device.post("/api/device-commands", json={"operationId": operation or str(uuid4()), "device": target, "action": action, "args": CHART if args is None else args})

def detail(reply): return reply.json()["detail"]

def test_phone_shows_a_chart_on_the_mac(phone, mac):
    reply = send(phone)
    assert reply.status_code == 200, reply.text
    command = reply.json()["command"]
    assert command["status"] == "queued" and command["target"]["id"] == mac.id and command["sender"]["current"] is True and "args" not in command
    inbox = mac.get("/api/device-commands/inbox").json()["items"]
    assert [item["id"] for item in inbox] == [command["id"]] and inbox[0]["args"] == CHART and inbox[0]["status"] == "delivered"
    assert mac.get("/api/device-commands/inbox").json()["items"] == []  # leased, so not handed out twice
    done = mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "done", "message": "Shown"})
    assert done.status_code == 200 and done.json()["command"]["status"] == "done"
    seen = phone.get(f"/api/device-commands/{command['id']}").json()["command"]
    assert seen["status"] == "done" and seen["statusLabel"] == "Done" and seen["target"]["displayName"] == "Mac (Studio)"

def test_device_list_excludes_this_device_and_shows_what_each_can_do(phone, mac):
    items = phone.get("/api/device-commands/devices").json()["items"]
    assert [(item["id"], item["actions"]) for item in items] == [(mac.id, ["show_card", "open_url"])]
    assert mac.get("/api/device-commands/devices").json()["items"][0]["actions"] == ["show_card"]

def test_names_resolve_by_platform_word_name_or_id(client, phone, mac):
    for name in ("mac", "my Mac", "MacBook", "Mac (Studio)", mac.id, "studio"):
        reply = send(phone, name)
        assert reply.status_code == 200 and reply.json()["command"]["target"]["id"] == mac.id, (name, reply.text)
    assert send(mac, "phone").json()["command"]["target"]["id"] == phone.id

def test_unknown_self_and_ambiguous_targets_are_refused(client, phone, mac):
    assert detail(send(phone, "fridge"))["code"] == "device_not_found"
    assert detail(send(phone, phone.id))["code"] == "same_device"
    Device(client, platform="macos", name="Mac (Office)")
    store.clock.advance(minutes=5)  # both Macs offline: ambiguous
    reply = send(phone, "mac")
    assert reply.status_code == 409 and detail(reply)["code"] == "ambiguous_device" and len(detail(reply)["devices"]) == 2
    mac.get("/api/device-commands/devices")  # the studio Mac checks in, so it is the only one online
    assert send(phone, "mac").json()["command"]["target"]["id"] == mac.id

def test_other_users_devices_are_never_targets(client, phone):
    bob_mac = Device(client, user="bob", platform="macos", name="Mac (Studio)")
    assert detail(send(phone, "mac"))["code"] == "device_not_found"
    assert detail(send(phone, bob_mac.id))["code"] == "device_not_found"
    command = send(Device(client, platform="macos"), "phone").json()["command"]
    assert bob_mac.get(f"/api/device-commands/{command['id']}").status_code == 404
    assert bob_mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "done"}).status_code == 404

def test_open_url_only_on_a_mac_and_only_safe_urls(phone, mac):
    assert detail(send(mac, "phone", "open_url", {"url": "https://example.com"}))["code"] == "unsupported_on_device"
    for bad in ("javascript:alert(1)", "file:///etc/passwd", "https://user:pw@example.com", "https://exa mple.com", "ftp://example.com", ""):
        assert detail(send(phone, "mac", "open_url", {"url": bad}))["code"] == "invalid_url", bad
    command = send(phone, "mac", "open_url", {"url": "example.com/a"}).json()["command"]
    assert command["label"] == "Open https://example.com/a"
    assert mac.get("/api/device-commands/inbox").json()["items"][0]["args"] == {"url": "https://example.com/a"}

def test_cards_are_checked_before_sending(phone, mac):
    for bad in ({"kind": "browser", "title": "x"}, {"kind": "note", "title": ""}, {"kind": "checklist", "title": "x"}, {"kind": "note", "title": "x", "chart": {}},
                {"kind": "note", "title": "x", "extra": 1}, {"kind": "note", "title": "x", "body": "y" * 1201}):
        assert detail(send(phone, args=bad))["code"] == "invalid_card", bad

def test_a_retried_send_is_one_command(phone, mac):
    operation = str(uuid4())
    first, again = send(phone, operation=operation), send(phone, operation=operation)
    assert first.json()["command"]["id"] == again.json()["command"]["id"]
    assert len(mac.get("/api/device-commands/inbox").json()["items"]) == 1
    assert detail(send(phone, args={"kind": "note", "title": "other"}, operation=operation))["code"] == "operation_conflict"

def test_tap_flow_on_the_mac_and_only_the_target_reports(phone, mac):
    command = send(phone, "mac", "open_url", {"url": "https://example.com"}).json()["command"]
    mac.get("/api/device-commands/inbox")
    assert detail(phone.post(f"/api/device-commands/{command['id']}/result", json={"status": "done"}))["code"] == "not_target"
    waiting = mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "needs_tap"}).json()["command"]
    assert waiting["status"] == "needs_tap" and waiting["statusLabel"] == "Waiting for a tap on the device"
    store.clock.advance(minutes=30)  # longer than the pick-up window, shorter than the tap window
    assert phone.get(f"/api/device-commands/{command['id']}").json()["command"]["status"] == "needs_tap"
    assert mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "declined"}).json()["command"]["status"] == "declined"
    late = mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "done"})
    assert late.status_code == 409 and detail(late)["code"] == "already_finished"
    assert mac.post(f"/api/device-commands/{command['id']}/result", json={"status": "declined"}).status_code == 200  # same report is idempotent

def test_unclaimed_commands_expire_and_are_never_delivered_late(phone, mac):
    command = send(phone).json()["command"]
    store.clock.advance(seconds=301)
    assert mac.get("/api/device-commands/inbox").json()["items"] == []
    assert phone.get(f"/api/device-commands/{command['id']}").json()["command"]["status"] == "expired"

def test_a_lost_lease_redelivers_until_expiry(phone, mac):
    command = send(phone).json()["command"]
    assert len(mac.get("/api/device-commands/inbox").json()["items"]) == 1
    store.clock.advance(seconds=31)
    assert [item["id"] for item in mac.get("/api/device-commands/inbox").json()["items"]] == [command["id"]]

def test_pending_commands_per_device_are_capped(phone, mac):
    for _ in range(20):
        assert send(phone).status_code == 200
    assert detail(send(phone))["code"] == "too_many_pending"

def test_a_revoked_target_is_not_found(phone, mac):
    mac.post("/api/devices/current/revoke")
    assert detail(send(phone))["code"] == "device_not_found"

def test_requests_without_a_device_credential_are_refused(client, mac):
    reply = client.get("/api/device-commands/inbox", headers={"X-Test-User": "alice"})
    assert reply.status_code == 401 and detail(reply)["code"] == "device_unregistered"
