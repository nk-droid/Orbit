"""Build a workflow draft from recorded activity, and validate every change to it."""
import copy
import json
import re
import time
from itertools import groupby
from uuid import uuid4
from orbit.browser import store as browser_store
from orbit.browser.urls import origin
from .adapters import ADAPTERS, EXCLUDED
from .adapters.browser import BrowserAdapter
from .config import LIMITS, VALIDATOR, WorkflowError, canonical, digest, seal, slugify, unseal
from .store import database, loads
from .templates import PLACEHOLDER, names
from . import trace

DRAFT_PRIVATE: dict[tuple, dict] = {}  # used only when no data key is configured
CONTROL_KINDS = ("collect", "assist", "choose", "ask", "foreach", "if")


# ---------- walking definitions ----------

def walk(steps, parents=()):
    for step in steps:
        yield step, parents
        if step["kind"] in ("foreach", "if"):
            yield from walk(step["steps"], parents + (step,))


def find_step(steps, identifier):
    for step, parents in walk(steps):
        if step["id"] == identifier:
            return step, parents
    raise WorkflowError("unknown_step", f"There is no step {identifier!r}.", 422)


def container(steps, identifier):
    """The list that directly contains the step with this id."""
    for index, step in enumerate(steps):
        if step["id"] == identifier:
            return steps, index
        if step["kind"] in ("foreach", "if"):
            found = container(step["steps"], identifier)
            if found:
                return found
    return None


def signature(step):
    """What a write/consequential step does, independent of parameter values."""
    args = step.get("args", {})
    if step["capability"] == "browser" and step["op"] == "act":
        target = args.get("target") or {}
        return ("browser", "act", args.get("action"), target.get("role"), target.get("name"))
    if step["capability"] == "browser" and step["op"] == "fill":
        return ("browser", "fill", tuple(sorted((f["target"].get("role"), f["target"].get("name"), bool(f.get("submit"))) for f in args.get("fields", []))))
    if step["capability"] == "google":
        return ("google", "call", args.get("service"), args.get("toolName"), args.get("connectionId"))
    return (step["capability"], step["op"])


def scope_of(definition):
    capabilities, sites, connections = set(), set(), set()
    for step, _ in walk(definition["steps"]):
        if step["kind"] == "step":
            adapter = ADAPTERS[step["capability"]]
            capabilities.add(step["capability"])
            sites |= adapter.sites(step)
            connections |= adapter.connections(step)
        if step["kind"] in ("collect", "assist"):
            capabilities |= {c for c in step["allow"] if step["allow"][c]}
        if step["kind"] == "foreach" and "literal" in step["over"]:
            for value in step["over"]["literal"]:
                if origin(value):
                    sites.add(origin(value))
    return capabilities, sites, connections


# ---------- draft from trace ----------

def build(uid, name, since=None):
    events = trace.recent(uid, since)
    if not events:
        raise WorkflowError("no_activity", "Orbit hasn't recorded anything you did in the last day to save. Do the task once, then save it.", 409)
    for event in events:
        if event["capability"] == "browser" and event["op"] == "type" and event["record"]:
            row = browser_store.get(uid, event["record"])
            event["literal"] = row["text"] if row and row["status"] == "succeeded" else ""
    steps = []
    for capability, group in groupby(events, key=lambda e: e["capability"]):
        if capability in ADAPTERS and capability not in EXCLUDED:
            steps += ADAPTERS[capability].from_events(list(group))
    if not steps:
        raise WorkflowError("no_activity", "Nothing recorded recently can be replayed.", 409)
    parameters, private, suggestions, used = [], {}, [], set()
    for index, step in enumerate(steps, 1):
        step["id"] = f"s{index}"
        event = step.pop("_event", None)
        for field in step.get("args", {}).get("fields", []):
            label = field.pop("_label", None) or "Value"
            personal = field.pop("_personal", False)
            literal = field["value"]
            if not literal:
                continue
            pname = _unique(re.sub(r"[^a-z0-9_]+", "_", label.lower()).strip("_")[:28] or "value", used)
            parameters.append({"name": pname, "label": label[:80], "type": "email" if "@" in literal else "text", "kind": "private" if personal else "public",
                               **({} if personal else {"default": literal})})
            if personal:
                private[pname] = literal
            field["value"] = "{{" + pname + "}}"
        if step["capability"] == "browser":
            for candidate in BrowserAdapter.candidate_parameters(step):
                suggestions.append({"kind": "parameter", "stepId": step["id"], **candidate})
    suggestions += _repeats(steps)
    capabilities, sites, connections = scope_of({"steps": steps})
    for event in events:
        if event["capability"] == "browser" and event["args"].get("url") and origin(event["args"]["url"]):
            sites.add(origin(event["args"]["url"]))
    definition = {"name": name[:80] or "My workflow", "slug": slugify(name), "aliases": [], "description": "",
                  "scope": {"capabilities": sorted(capabilities), "sites": sorted(sites), "connections": sorted(connections)},
                  "parameters": parameters, "policy": {"runGrant": True, "batchFormReview": True}, "steps": steps}
    trace_scope = {"capabilities": sorted({e["capability"] for e in events}), "sites": sorted(sites), "connections": sorted(connections),
                   "signatures": sorted({canonical(signature(s)) for s, _ in walk(steps) if s["kind"] == "step"})}
    errors = validate(definition, trace_scope)
    if errors:
        raise WorkflowError("invalid_draft", "The recorded activity couldn't be turned into a workflow: " + "; ".join(errors[:5]), 422)
    identifier, now = str(uuid4()), time.time()
    with database() as db:
        db.execute("INSERT INTO workflow_drafts (uid,id,workflow_id,revision,definition,trace_scope,suggestions,private,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (uid, identifier, None, 1, json.dumps(definition), json.dumps(trace_scope), json.dumps(suggestions), seal(private), now, now))
    if private and seal(private) is None:
        DRAFT_PRIVATE[(uid, identifier)] = private
    return identifier


def from_saved(uid, workflow):
    """Edit a saved workflow: a new draft whose trace scope is the saved version's own scope."""
    definition = workflow["definition"]
    trace_scope = {"capabilities": definition["scope"]["capabilities"], "sites": definition["scope"]["sites"], "connections": definition["scope"]["connections"],
                   "signatures": sorted({canonical(signature(s)) for s, _ in walk(definition["steps"]) if s["kind"] == "step"})}
    identifier, now = str(uuid4()), time.time()
    with database() as db:
        db.execute("INSERT INTO workflow_drafts (uid,id,workflow_id,revision,definition,trace_scope,suggestions,private,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (uid, identifier, workflow["id"], 1, json.dumps(definition), json.dumps(trace_scope), "[]", workflow["privateSealed"], now, now))
    return identifier


def _unique(name, used):
    base, index = name, 2
    while name in used:
        name = f"{base}_{index}"[:32]; index += 1
    used.add(name)
    return name


def _repeats(steps):
    """Consecutive segments (each starting with an open) that do the same thing on different pages."""
    segments, current = [], []
    for step in steps:
        if step["capability"] == "browser" and step["op"] == "open" and current:
            segments.append(current); current = []
        current.append(step)
    if current:
        segments.append(current)
    found, start = [], 0
    while start < len(segments):
        shape = [canonical(signature(s)) if s["op"] != "open" else "open" for s in segments[start]]
        end = start + 1
        while end < len(segments) and [canonical(signature(s)) if s["op"] != "open" else "open" for s in segments[end]] == shape:
            end += 1
        if end - start >= 2 and segments[start][0]["op"] == "open":
            found.append({"kind": "foreach", "stepIds": [s["id"] for seg in segments[start:end] for s in seg],
                          "keep": [s["id"] for s in segments[start]], "values": [seg[0]["args"]["url"] for seg in segments[start:end]]})
        start = end
    return found


# ---------- validation ----------

def validate(definition, trace_scope, user_sites=()):
    errors = [f"{'/'.join(map(str, e.path)) or 'definition'}: {e.message}"[:300] for e in VALIDATOR.iter_errors(definition)]
    if errors:
        return errors
    total, ids = 0, set()
    params = {p["name"]: p for p in definition["parameters"]}
    private = {n for n, p in params.items() if p["kind"] == "private"}
    documents = {n for n, p in params.items() if p["type"] == "document"}
    signatures = set(trace_scope.get("signatures", []))
    defined = set()

    def check(steps, vars_):
        nonlocal total
        for step in steps:
            total += 1
            if step["id"] in ids:
                errors.append(f"Step id {step['id']} is used twice.")
            ids.add(step["id"])
            refs = names(step.get("args") or {}) + names(step.get("instruction", "")) + names(step.get("dedupe", ""))
            visible = {**vars_, step["as"]: True} if step["kind"] == "foreach" else vars_  # a loop's key is computed per item
            for root, field in refs:
                if root not in params and root not in visible and root not in defined and root != "run":
                    errors.append(f"Step {step['id']} uses {{{{{root}}}}}, which isn't defined before it.")
            used_private = {root for root, _ in refs if root in private}
            if step["kind"] == "step":
                adapter = ADAPTERS.get(step["capability"])
                if adapter is None or step["capability"] in EXCLUDED:
                    errors.append(f"Step {step['id']} uses an unsupported capability."); continue
                errors.extend(adapter.validate(step, definition))
                spec = adapter.ops.get(step["op"])
                if spec is None:
                    continue
                effect = adapter.classify(step)
                if effect in ("write", "consequential") and not spec.model_insertable and canonical(signature(step)) not in signatures:
                    errors.append(f"Step {step['id']} does something you didn't do in the recorded session.")
                if used_private and (spec.runs_on == "device" or step["capability"] == "cards"):
                    errors.append(f"Step {step['id']} can't use private values, because it runs on a device or is shown as a card.")
                doc_refs = {root for root, _ in names(step.get("args", {}).get("document", ""))}
                if step["op"] == "attach" and (not doc_refs or not doc_refs <= documents):
                    errors.append(f"Step {step['id']} must attach a document parameter.")
                if step["op"] != "attach" and {root for root, _ in refs} & documents:
                    errors.append(f"Step {step['id']} can't use a document outside an attach step.")
            elif step["kind"] in ("collect", "assist"):
                if used_private:
                    errors.append(f"Step {step['id']} can't give private values to the assistant.")
                for capability, ops in step["allow"].items():
                    adapter = ADAPTERS.get(capability)
                    if adapter is None:
                        errors.append(f"Step {step['id']} allows an unknown capability {capability}.")
                    elif capability == "browser":
                        allowed = {"start", "status", "navigate", "back", "snapshot", "find", "wait", "tabs", "click", "type", "select", "press"}
                        if not set(ops) <= allowed:
                            errors.append(f"Step {step['id']} allows unsupported browser operations.")
                defined.add(step["into"])
            elif step["kind"] == "choose":
                if step["from"] not in defined:
                    errors.append(f"Step {step['id']} chooses from {step['from']}, which isn't collected earlier.")
                defined.add(step["into"])
            elif step["kind"] == "ask":
                if step["param"] not in params:
                    errors.append(f"Step {step['id']} asks for an unknown parameter.")
            elif step["kind"] == "foreach":
                if "list" in step["over"] and step["over"]["list"] not in defined:
                    errors.append(f"Step {step['id']} loops over {step['over']['list']}, which isn't produced earlier.")
                if vars_:
                    errors.append(f"Step {step['id']}: loops can only be one level deep.")
                if used_private:
                    errors.append(f"Step {step['id']}: a loop's key can't use private values.")
                check(step["steps"], {**vars_, step["as"]: True})
            elif step["kind"] == "if":
                if step["when"]["output"] not in defined:
                    errors.append(f"Step {step['id']} checks {step['when']['output']}, which isn't produced earlier.")
                check(step["steps"], vars_)

    check(definition["steps"], {})
    if total > LIMITS["steps"]:
        errors.append(f"A workflow can have at most {LIMITS['steps']} steps.")
    capabilities, sites, connections = scope_of(definition)
    allowed_sites = set(trace_scope.get("sites", [])) | set(user_sites)
    if not sites <= allowed_sites:
        errors.append("The workflow uses sites you didn't visit: " + ", ".join(sorted(sites - allowed_sites)) + ". Add them on the card if you mean to.")
    if not connections <= set(trace_scope.get("connections", [])):
        errors.append("The workflow uses a Google account you didn't use in the session.")
    if set(definition["scope"]["sites"]) != sites or set(definition["scope"]["capabilities"]) != capabilities:
        errors.append("The workflow's scope doesn't match its steps.")
    return errors


# ---------- changes ----------

MODEL_OPS = {"set_meta", "rename_param", "make_private", "parameterize", "add_parameter", "insert", "wrap_foreach", "remove_step", "mark_consequential"}
USER_OPS = {"set_default", "set_private_value", "set_document", "unmark_consequential", "add_site", "remove_site", "set_policy", "rename"}


def _replace_literal(value, literal, placeholder):
    if isinstance(value, str):
        return value.replace(literal, placeholder) if literal in value else value
    if isinstance(value, dict):
        return {k: _replace_literal(v, literal, placeholder) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_literal(v, literal, placeholder) for v in value]
    return value


REQUIRED = {"rename": ("name",), "rename_param": ("from", "to"), "make_private": ("param",), "parameterize": ("stepId", "literal", "param"), "add_parameter": ("name",),
            "insert": ("step",), "remove_step": ("stepId",), "mark_consequential": ("stepId",), "unmark_consequential": ("stepId",), "set_default": ("param", "value"),
            "set_private_value": ("param", "value"), "set_document": ("param", "documentId"), "add_site": ("origin",), "remove_site": ("origin",)}
def apply_change(definition, change, source, draft_private, user_sites, suggestions):
    """One edit to a draft. A change missing a field, or naming a parameter, step or suggestion that isn't there, is a 422 (never a KeyError)."""
    if not isinstance(change, dict): raise WorkflowError("invalid_change", "A change must be an object.", 422)
    op = change.get("op")
    missing = [key for key in REQUIRED.get(op, ()) if key not in change]
    if op == "wrap_foreach" and "suggestion" not in change: missing += [key for key in ("stepIds", "over") if key not in change]
    if missing: raise WorkflowError("invalid_change", f"The {op} change needs {', '.join(missing)}.", 422)
    try: return _apply_change(definition, change, source, draft_private, user_sites, suggestions)
    except (KeyError, IndexError, TypeError, AttributeError, StopIteration, ValueError) as error:
        raise WorkflowError("invalid_change", f"The {op} change refers to something that isn't in this draft or has the wrong shape.", 422) from error
def _apply_change(definition, change, source, draft_private, user_sites, suggestions):
    op = change.get("op")
    if op not in MODEL_OPS | USER_OPS and source == "model":
        raise WorkflowError("invalid_change", "Each change is an object with an op and its fields: " + "; ".join(f"{name} ({', '.join(REQUIRED.get(name, ())) or 'name, description or aliases'})" for name in sorted(MODEL_OPS - {"wrap_foreach"}))
                            + ', wrap_foreach (stepIds, over). Example: [{"op":"parameterize","stepId":"s1","literal":"Acme","param":"client","askEachTime":true}]', 422)
    if op not in (MODEL_OPS if source == "model" else MODEL_OPS | USER_OPS):
        raise WorkflowError("change_not_allowed", f"{op!r} isn't a change this {'assistant' if source == 'model' else 'card'} can make.", 403)
    params = {p["name"]: p for p in definition["parameters"]}
    if op == "set_meta":
        for key in ("description",):
            if key in change:
                definition[key] = str(change[key])[:500]
        if "aliases" in change:
            definition["aliases"] = [str(a)[:80] for a in change["aliases"]][:5]
        if "name" in change:
            definition["name"] = str(change["name"])[:80]; definition["slug"] = slugify(definition["name"])
    elif op == "rename" :
        definition["name"] = str(change["name"])[:80]; definition["slug"] = slugify(definition["name"])
    elif op == "rename_param":
        old, new = change["from"], change["to"]
        if old not in params or new in params:
            raise WorkflowError("invalid_change", "Choose an existing parameter and an unused new name.", 422)
        params[old]["name"] = new
        if change.get("label"):
            params[old]["label"] = str(change["label"])[:80]
        definition["steps"] = json.loads(re.sub(r"\{\{\s*" + re.escape(old) + r"\s*(\.[a-zA-Z_][\w]*)?\}\}", lambda m: "{{" + new + (m.group(1) or "") + "}}", json.dumps(definition["steps"])))
        if old in draft_private:
            draft_private[new] = draft_private.pop(old)
    elif op == "make_private":
        param = params[change["param"]]
        if param["kind"] == "public":
            param["kind"] = "private"
            if "default" in param:
                draft_private[param["name"]] = param.pop("default")
    elif op == "parameterize":
        step, _ = find_step(definition["steps"], change["stepId"])
        literal, pname = str(change["literal"]), change["param"]
        if not literal or literal not in json.dumps(step.get("args", {}), ensure_ascii=False) and literal not in canonical(step.get("args", {})):
            raise WorkflowError("invalid_change", "That value isn't in the step.", 422)
        if pname in params:
            raise WorkflowError("invalid_change", "That parameter already exists.", 422)
        placeholder = "{{" + pname + "}}"
        if step["capability"] == "browser" and step["op"] == "open":
            from urllib.parse import quote
            step["args"]["url"] = step["args"]["url"].replace(quote(literal, safe=""), placeholder).replace(literal, placeholder)
        else:
            step["args"] = _replace_literal(step["args"], literal, placeholder)
        definition["parameters"].append({"name": pname, "label": str(change.get("label") or pname)[:80], "type": change.get("type", "text"), "kind": "public", **({} if change.get("askEachTime") is True else {"default": literal})})
    elif op == "add_parameter":
        # A new input with no value: public defaults and files are set on the card, private values at run time.
        pname = change.get("name")
        if pname in params:
            raise WorkflowError("invalid_change", "That parameter already exists.", 422)
        kind = "private" if change.get("kind") == "private" else "public"
        param = {"name": pname, "label": str(change.get("label") or pname)[:80], "type": change.get("type", "text"), "kind": kind}
        if kind == "public" and change.get("default") and param["type"] != "document":
            param["default"] = str(change["default"])[:2000]
        definition["parameters"].append(param)
    elif op == "insert":
        new = copy.deepcopy(change["step"])
        if new.get("kind") == "step":
            adapter = ADAPTERS.get(new.get("capability"))
            if adapter is None or not adapter.ops.get(new.get("op")) or not adapter.ops[new["op"]].model_insertable:
                raise WorkflowError("invalid_change", "The assistant can only add read, display or attach steps; everything else must come from what you did.", 422)
        elif new.get("kind") not in CONTROL_KINDS:
            raise WorkflowError("invalid_change", "Unsupported step kind.", 422)
        if change.get("after") is None:
            definition["steps"].insert(0, new)
        else:
            found = container(definition["steps"], change["after"])
            if not found:
                raise WorkflowError("unknown_step", "That step doesn't exist.", 422)
            target, index = found
            target.insert(index + 1, new)
    elif op == "wrap_foreach":
        if "suggestion" in change:
            suggestion = suggestions[int(change["suggestion"])]
            if suggestion.get("kind") != "foreach":
                raise WorkflowError("invalid_change", "That suggestion isn't a loop.", 422)
            remove = [i for i in suggestion["stepIds"] if i not in suggestion["keep"]]
            keep, over = suggestion["keep"], {"literal": suggestion["values"]}
        else:
            remove, keep, over = [], change["stepIds"], change["over"]
        alias = change.get("as", "item")
        found = container(definition["steps"], keep[0])
        if not found:
            raise WorkflowError("unknown_step", "That step doesn't exist.", 422)
        target, index = found
        kept = [s for s in target if s["id"] in keep]
        if [s["id"] for s in target[index:index + len(keep)]] != keep:
            raise WorkflowError("invalid_change", "A loop must wrap consecutive steps.", 422)
        for replacement in change.get("replace", []):
            step = next(s for s in kept if s["id"] == replacement["stepId"])
            step["args"] = _replace_literal(step["args"], str(replacement["literal"]), replacement["with"])
        if "suggestion" in change and kept and kept[0]["op"] == "open":
            kept[0]["args"]["url"] = "{{" + alias + "}}"
        loop = {"id": change.get("id", f"loop{index + 1}"), "kind": "foreach", "over": over, "as": alias, "steps": kept}
        if change.get("dedupe"):
            loop["dedupe"] = str(change["dedupe"])[:300]
        target[index:index + len(keep)] = [loop]
        for identifier in remove:
            found = container(definition["steps"], identifier)
            if found:
                found[0].pop(found[1])
    elif op == "remove_step":
        found = container(definition["steps"], change["stepId"])
        if not found:
            raise WorkflowError("unknown_step", "That step doesn't exist.", 422)
        found[0].pop(found[1])
    elif op == "mark_consequential":
        step, _ = find_step(definition["steps"], change["stepId"])
        step["consequential"] = True
    elif op == "unmark_consequential":
        step, _ = find_step(definition["steps"], change["stepId"])
        step["consequential"] = False
    elif op == "set_default":
        param = params[change["param"]]
        if param["kind"] == "private":
            raise WorkflowError("invalid_change", "Use set_private_value for private values.", 422)
        param["default"] = str(change["value"])[:2000]
    elif op == "set_private_value":
        param = params[change["param"]]
        if param["kind"] != "private":
            raise WorkflowError("invalid_change", "That parameter isn't private.", 422)
        draft_private[param["name"]] = str(change["value"])[:2000]
    elif op == "set_document":
        param = params[change["param"]]
        if param["type"] != "document":
            raise WorkflowError("invalid_change", "That parameter isn't a document.", 422)
        param["default"] = str(change["documentId"])
    elif op == "add_site":
        value = origin(change["origin"])
        if not value:
            raise WorkflowError("invalid_change", "Use a site like https://example.com.", 422)
        user_sites.add(value)
    elif op == "remove_site":
        user_sites.discard(change["origin"])
    elif op == "set_policy":
        for key in ("runGrant", "batchFormReview"):
            if key in change:
                definition["policy"][key] = bool(change[key])
    capabilities, sites, connections = scope_of(definition)
    definition["scope"] = {"capabilities": sorted(capabilities), "sites": sorted(sites), "connections": sorted(connections)}
    return definition


def consequential_ids(definition):
    return {step["id"] for step, _ in walk(definition["steps"]) if step["kind"] == "step" and ADAPTERS[step["capability"]].classify(step) == "consequential"}


def save_digest(definition, private_names):
    return digest({"definition": definition, "private": sorted(private_names)})
