import asyncio
import ipaddress
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, assume, given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from orbit.accounts import Account, current_account
from orbit.browser import config, gateway, sessions
from orbit.browser.config import BrowserError
from orbit.browser.egress import EgressProxy
from orbit.browser.urls import ip_literal, public_address, validate_navigation
from orbit.main import app
from browser_fake import FakeBrowser

FIXTURE = json.loads((Path(__file__).resolve().parents[2] / "shared/fixtures/browser-urls.json").read_text())
PRIVATE_V4 = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "0.0.0.0/8", "224.0.0.0/4", "240.0.0.0/4")]
PRIVATE_V6 = [ipaddress.ip_network(n) for n in ("::1/128", "fe80::/10", "fc00::/7", "ff00::/8")]


def addresses_in(networks):
    return st.sampled_from(networks).flatmap(lambda net: st.integers(0, net.num_addresses - 1).map(lambda i: net[i]))


def ipv4_encodings(address):
    value = int(address)
    a, b, c, d = address.packed
    return [str(address), str(value), hex(value), "0" + oct(value)[2:], f"{a}.{(b << 16) | (c << 8) | d}", f"{a}.{b}.{(c << 8) | d}",
            f"[::ffff:{address}]", f"0x{a:02x}.0x{b:02x}.0x{c:02x}.0x{d:02x}"]


def test_shared_url_fixture():
    for url in FIXTURE["allowed"]:
        validate_navigation(url)
    for url in FIXTURE["blocked"]:
        with pytest.raises(BrowserError):
            validate_navigation(url)
    assert all(public_address(a) for a in FIXTURE["publicAddresses"])
    assert not any(public_address(a) for a in FIXTURE["privateAddresses"])


@settings(max_examples=300)
@given(addresses_in(PRIVATE_V4), st.sampled_from(["http", "https"]), st.sampled_from(["", ":80", ":443"]))
def test_no_encoding_of_a_private_ipv4_address_is_navigable(address, scheme, port):
    assert not public_address(str(address))
    for host in ipv4_encodings(address):
        with pytest.raises(BrowserError):
            validate_navigation(f"{scheme}://{host}{port}/")


@settings(max_examples=200)
@given(addresses_in(PRIVATE_V6))
def test_private_ipv6_addresses_are_never_public_or_navigable(address):
    assert not public_address(str(address))
    with pytest.raises(BrowserError):
        validate_navigation(f"https://[{address}]/")


@settings(max_examples=300)
@given(st.text(min_size=1, max_size=120))
def test_any_accepted_url_is_public_web_on_standard_ports(raw):
    try:
        url = validate_navigation(raw)
    except BrowserError:
        return
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    assert parts.scheme in ("http", "https") and parts.port in (None, 80, 443)
    assert parts.username is None and parts.password is None
    assert not ip_literal(parts.hostname) and "." in parts.hostname
    assert not parts.hostname.endswith((".local", ".localhost", ".internal", ".home.arpa")) and parts.hostname != "localhost"


@settings(max_examples=300)
@given(st.lists(st.one_of(addresses_in(PRIVATE_V4).map(str), addresses_in(PRIVATE_V6).map(str),
                          st.ip_addresses(v=4).map(str)), min_size=1, max_size=4), st.sampled_from([80, 443, 22, 8080]))
def test_proxy_only_connects_when_every_resolved_address_is_public(answers, port):
    async def resolver(host, p):
        return answers
    chosen = asyncio.run(EgressProxy(resolver=resolver).authorize("site.example", port))
    if port in (80, 443) and all(public_address(a) for a in answers):
        assert chosen == answers[0]
    else:
        assert chosen is None


@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(max_size=2000))
def test_snapshot_parsing_never_raises_or_leaks_ref_markup(text):
    refs = gateway.parse_refs(text)
    assert all("[ref=" not in value and len(value) <= 300 for value in refs.values())
    gateway.parse_page(text)


class ApprovalMachine(RuleBasedStateMachine):
    """Clicks never run more often than approvals or grants allow, and terminal states stay terminal."""

    @initialize()
    def start(self):
        self.fake = FakeBrowser()
        self._connector, self._timeout = sessions.CONNECTOR, config.LIMITS["toolTimeoutSeconds"]
        sessions.CONNECTOR = self.fake.connector
        gateway._replays.clear()
        app.dependency_overrides[current_account] = lambda: Account(uid="alice", email="t@example.invalid", emailVerified=True)
        self.client = TestClient(app).__enter__()
        assert self.post(operation="start")["status"] == "ok"
        page = self.post(operation="navigate", url="https://shop.example/")
        self.button = next(line.split("[ref=")[1].split("]")[0] for line in page["snapshot"].splitlines() if "Add to basket" in line)
        self.actions = {}
        self.terminal = {}
        self.authorised = 0

    def post(self, **body):
        body.setdefault("operationId", str(uuid4()))
        return self.client.post("/api/browser/tool", json=body).json()

    def teardown(self):
        if hasattr(self, "client"):
            self.client.__exit__(None, None, None)
        sessions.CONNECTOR = getattr(self, "_connector", sessions.CONNECTOR)
        app.dependency_overrides.clear()

    @rule()
    def propose(self):
        result = self.post(operation="click", ref=self.button, element="Add to basket")
        if result["status"] in ("approval_required", "succeeded", "stale", "failed", "unknown") and "action" in result:
            self.actions[result["action"]["id"]] = result["action"]
            if result["action"]["decidedBy"] == "grant":
                self.authorised += 1

    @rule(data=st.data())
    def approve(self, data):
        assume(self.actions)
        action = self.actions[data.draw(st.sampled_from(sorted(self.actions)))]
        before = self.client.get(f"/api/browser/actions/{action['id']}").json()["action"]["status"]
        response = self.client.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": action["digest"]})
        if before == "pending_approval" and response.json()["action"]["status"] != "expired":
            self.authorised += 1

    @rule(data=st.data())
    def approve_with_wrong_digest(self, data):
        assume(self.actions)
        action = self.actions[data.draw(st.sampled_from(sorted(self.actions)))]
        assert self.client.post(f"/api/browser/actions/{action['id']}/approve", json={"digest": "f" * 64}).status_code == 409

    @rule(data=st.data())
    def reject(self, data):
        assume(self.actions)
        self.client.post(f"/api/browser/actions/{data.draw(st.sampled_from(sorted(self.actions)))}/reject")

    @rule(name=st.sampled_from(["Add to basket", "Delete account"]))
    def page_changes(self, name):
        self.fake.mutate(self.button, name)

    @rule()
    def toggle_grant(self):
        session = sessions.MANAGER.get("alice")
        if session.grants:
            session.grants.clear()
        else:
            self.client.post(f"/api/browser/sessions/{session.id}/grants", json={"origin": "https://shop.example"})

    @invariant()
    def clicks_never_exceed_authorisations(self):
        if not hasattr(self, "fake"):
            return
        assert self.fake.count("browser_click") <= self.authorised

    @invariant()
    def terminal_states_never_change(self):
        if not hasattr(self, "actions"):
            return
        for identifier in self.actions:
            status = self.client.get(f"/api/browser/actions/{identifier}").json()["action"]["status"]
            if identifier in self.terminal:
                assert status == self.terminal[identifier], (identifier, self.terminal[identifier], status)
            elif status in ("succeeded", "failed", "unknown", "rejected", "expired", "stale"):
                self.terminal[identifier] = status


TestApprovalMachine = ApprovalMachine.TestCase
TestApprovalMachine.settings = settings(max_examples=25, stateful_step_count=15, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])
