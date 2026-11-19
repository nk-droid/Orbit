"""Reusable contract every workflow step adapter must pass.

A new capability (Slack, Calendar, ...) plugs into saved workflows by adding an
Adapter and a SAMPLES entry; it then has to pass check_adapter unchanged.
"""
from orbit.workflows.adapters import EFFECTS, Adapter
from orbit.workflows.draft import signature

ARG_TYPES = {"text", "url", "matcher", "fields", "list", "number", "json", "document", "bool"}

# One recorded trace event per capability, in the shape trace.recent() returns.
SAMPLES = {
    "browser": [{"capability": "browser", "op": "navigate", "args": {"url": "https://forms.example/apply"}},
                {"capability": "browser", "op": "type", "args": {"elementLine": 'textbox "Email"', "url": "https://forms.example/apply"}, "literal": "a@b.example"},
                {"capability": "browser", "op": "click", "args": {"elementLine": 'button "Submit application"', "url": "https://forms.example/apply"}}],
    "reminders": [{"capability": "reminders", "op": "create", "args": {"title": "Stretch", "delayMinutes": 30}}],
    "cards": [{"capability": "cards", "op": "note", "args": {"title": "Note", "body": "Body"}}],
    "device": [{"capability": "device", "op": "open_chrome", "args": {"action": "open", "url": "https://notes.example/"}}],
    "google": [{"capability": "google", "op": "call", "args": {"service": "gmail", "connectionId": "c1", "toolName": "send_email"}}],
}


def _definition(steps):
    return {"name": "x", "slug": "x", "scope": {"capabilities": [], "sites": [], "connections": []}, "parameters": [], "policy": {"runGrant": True, "batchFormReview": True}, "steps": steps}


def check_adapter(adapter: Adapter, events):
    assert adapter.capability and adapter.ops, "an adapter declares its capability and operations"
    for name, spec in adapter.ops.items():
        assert spec.runs_on in ("backend", "device"), name
        assert spec.effect in EFFECTS, name
        assert all(rule["type"] in ARG_TYPES for rule in spec.args.values()), name
        if spec.reentry:
            assert spec.effect == "read", f"{name}: only reads may be repeated to restore context"
        if spec.model_insertable:
            assert spec.effect in ("read", "local") or (adapter.capability, name) == ("browser", "attach"), \
                f"{name}: the assistant may only add reads, displays and approved attachments"

    steps = adapter.from_events(events)
    assert steps, "recorded activity becomes steps"
    for index, step in enumerate(steps, 1):
        step.pop("_event", None)
        step["id"] = f"s{index}"
        for field in step.get("args", {}).get("fields", []):
            field.pop("_label", None); field.pop("_personal", None)
        assert step["kind"] == "step" and step["capability"] == adapter.capability and step["op"] in adapter.ops
        assert adapter.validate(step, _definition(steps)) == [], step
        effect = adapter.classify(step)
        assert effect in EFFECTS
        assert adapter.classify({**step, "consequential": True}) == "consequential", "a consequential mark always wins"
        assert isinstance(signature(step), tuple)
        assert isinstance(adapter.sites(step), set) and isinstance(adapter.connections(step), set)

    # Validation refuses what the adapter doesn't declare.
    sample = steps[0]
    assert adapter.validate({**sample, "op": "no_such_op"}, _definition(steps)), "unknown operations are refused"
    assert adapter.validate({**sample, "args": {**sample["args"], "zz_unknown": 1}}, _definition(steps)), "unknown arguments are refused"
    return steps
