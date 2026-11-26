"""Workflow run engine: checkpointed, resumable, and bounded by each step's adapter rules."""
import asyncio
import json
import logging
import time
from datetime import date
from uuid import uuid4
from orbit import activity
from orbit.browser import gateway as browser_gateway, scope as browser_scope, store as browser_store
from orbit.browser.config import BrowserError
from orbit.browser.urls import origin, validate_navigation
from orbit.workspace.config import WorkspaceError
from orbit.workspace.screening import screen
from .adapters import ADAPTERS
from .config import LIMITS, TERMINAL, WAITING, WorkflowError, digest, seal, unseal
from .store import database, loads
from .templates import Context, names, render_text
from .draft import find_step, walk as walk_steps

LOG = logging.getLogger(__name__)
LOCKS: dict[str, asyncio.Lock] = {}
RUN_PRIVATE: dict[tuple, dict] = {}
_TASKS: set = set()


# ---------- persistence ----------

def load_workflow(uid, workflow_id, version=None):
    with database() as db:
        row = db.execute("SELECT * FROM workflows WHERE uid=? AND id=? AND deleted=0", (uid, workflow_id)).fetchone()
        if row is None:
            raise WorkflowError("not_found", "That workflow isn't available.", 404)
        defn = db.execute("SELECT definition FROM workflow_versions WHERE uid=? AND workflow_id=? AND version=?", (uid, workflow_id, version or row["version"])).fetchone()
    return {"id": row["id"], "name": row["name"], "slug": row["slug"], "version": version or row["version"], "definition": json.loads(defn["definition"]),
            "privateSealed": row["private"], "createdAt": row["created_at"], "updatedAt": row["updated_at"]}


def load_run(uid, run_id):
    with database() as db:
        row = db.execute("SELECT * FROM workflow_runs WHERE uid=? AND id=?", (uid, run_id)).fetchone()
    if row is None:
        raise WorkflowError("not_found", "That run isn't available.", 404)
    run = dict(row)
    run["params"], run["outputs"], run["state"] = json.loads(run["params"]), json.loads(run["outputs"]), json.loads(run["state"])
    run["privateValues"] = unseal(run["private"]) if run["private"] else RUN_PRIVATE.get((uid, run_id), {})
    return run


def save_run(uid, run):
    sealed = seal(run["privateValues"]) if run["privateValues"] else None
    if run["privateValues"] and sealed is None:
        RUN_PRIVATE[(uid, run["id"])] = run["privateValues"]
    with database() as db:
        db.execute("UPDATE workflow_runs SET status=?, reason=?, params=?, private=?, outputs=?, state=?, executed=?, waiting_since=?, updated_at=? WHERE uid=? AND id=?",
                   (run["status"], run["reason"], json.dumps(run["params"]), sealed, json.dumps(run["outputs"]), json.dumps(run["state"]), run["executed"],
                    run["waiting_since"], time.time(), uid, run["id"]))


def get_cp(uid, run_id, path):
    with database() as db:
        row = db.execute("SELECT * FROM workflow_steps WHERE uid=? AND run_id=? AND path=?", (uid, run_id, path)).fetchone()
    return {"path": row["path"], "kind": row["kind"], "status": row["status"], "data": json.loads(row["data"]), "error": row["error"]} if row else None


def put_cp(uid, run_id, path, kind, status, data=None, error=None):
    with database() as db:
        db.execute("INSERT INTO workflow_steps (uid,run_id,path,kind,status,data,error,updated_at) VALUES (?,?,?,?,?,?,?,?) "
                   "ON CONFLICT(uid,run_id,path) DO UPDATE SET status=excluded.status, data=excluded.data, error=excluded.error, updated_at=excluded.updated_at",
                   (uid, run_id, path, kind, status, json.dumps(data or {}), error, time.time()))


def checkpoints(uid, run_id):
    with database() as db:
        rows = db.execute("SELECT * FROM workflow_steps WHERE uid=? AND run_id=? ORDER BY updated_at, path", (uid, run_id)).fetchall()
    return [{"path": r["path"], "kind": r["kind"], "status": r["status"], "data": json.loads(r["data"]), "error": r["error"]} for r in rows]


def ledger_status(uid, workflow_id, key):
    with database() as db:
        row = db.execute("SELECT status FROM workflow_ledger WHERE uid=? AND workflow_id=? AND key=?", (uid, workflow_id, key)).fetchone()
    return row["status"] if row else None


def ledger_put(uid, workflow_id, key, status, run_id):
    with database() as db:
        db.execute("INSERT INTO workflow_ledger (uid,workflow_id,key,status,run_id,at) VALUES (?,?,?,?,?,?) ON CONFLICT(uid,workflow_id,key) DO UPDATE SET status=excluded.status, run_id=excluded.run_id, at=excluded.at",
                   (uid, workflow_id, key, status, run_id, time.time()))


# ---------- context ----------

class ExecContext:
    def __init__(self, uid, run, definition, path, vars_, scope_key, checkpoint):
        self.uid, self.run_id, self.path, self.vars, self.scope_key = uid, run["id"], path, vars_, scope_key
        self.state, self.outputs, self.timezone = run["state"], run["outputs"], run["timezone"]
        self.policy, self.sites = definition["policy"], set(definition["scope"]["sites"])
        self.checkpoint_data = dict((checkpoint or {}).get("data") or {})
        self.attempt = self.checkpoint_data.get("attempt", 0)
        self.template = make_context(run, definition, vars_)

    def remember(self, **values):
        """Persist values an effect depends on before performing it, so a retry after a crash sends the identical request."""
        self.checkpoint_data.update(values)
        put_cp(self.uid, self.run_id, self.path, "step", "running", self.checkpoint_data)

    def apply_run_grants(self):
        if self.policy.get("runGrant"):
            browser_gateway.set_run_grants(self.uid, self.sites, time.time() + LIMITS["runGrantSeconds"])

    def guidance(self, index=None):
        return (self.checkpoint_data.get("guidance") or {}).get("-" if index is None else str(index))

    def document(self, identifier):
        with database() as db:
            row = db.execute("SELECT * FROM workflow_documents WHERE uid=? AND id=?", (self.uid, identifier)).fetchone()
        if row is None:
            raise WorkflowError("document_missing", "The file chosen for this workflow is no longer stored. Choose another on the run card.", 409)
        return {"path": row["path"], "name": row["name"]}


def make_context(run, definition, vars_, masked=False):
    labels = {p["name"]: p["label"] for p in definition["parameters"] if p["kind"] == "private"}
    return Context(run["params"], run["privateValues"], labels, vars_, run["outputs"], run["timezone"], masked)


# ---------- walking ----------

OUTCOME = {"failed": "failed", "unknown": "needs_check", "rejected": "skipped"}


def _wait(run, status):
    if run["status"] != status:
        run["waiting_since"] = time.time()
    run["status"] = status
    return "wait"


async def _walk(uid, run, workflow, steps, prefix, vars_, scope_key, in_item):
    definition = workflow["definition"]
    for step in steps:
        path = prefix + step["id"]
        cp = get_cp(uid, run["id"], path)
        status = cp["status"] if cp else None
        if status in ("done", "skipped"):
            continue
        if status in OUTCOME:
            if status == "failed" and step.get("optional"):
                continue
            if in_item:
                return OUTCOME[status]
            if status == "rejected":
                continue
            return OUTCOME[status]
        kind = step["kind"]
        if kind == "step":
            result = await _adapter_step(uid, run, workflow, step, path, vars_, scope_key, cp)
            if result == "wait":
                return "wait"
            if result in OUTCOME:
                if result == "failed" and step.get("optional"):
                    continue
                if in_item:
                    return OUTCOME[result]
                if result == "rejected":
                    continue
                return OUTCOME[result]
        elif kind in ("collect", "assist"):
            if status == "waiting_assistant":
                return _wait(run, "waiting_assistant")
            context = make_context(run, definition, vars_)
            data = {"type": kind, "instruction": render_text(step["instruction"], context), "allow": step["allow"], "sites": definition["scope"]["sites"]}
            data.update({"fields": step["fields"], "max": step["max"]} if kind == "collect" else {"maxChars": step["maxChars"]})
            put_cp(uid, run["id"], path, kind, "waiting_assistant", data)
            operations = set(step["allow"].get("browser", [])) | {"start", "status"}
            browser_scope.set_scope(uid, run["id"], path, operations, definition["scope"]["sites"])
            return _wait(run, "waiting_assistant")
        elif kind == "choose":
            if status == "waiting_user":
                return _wait(run, "waiting_user")
            items = run["outputs"].get(step["from"]) or []
            handled = _handled(uid, run, workflow, step["into"], items)
            put_cp(uid, run["id"], path, kind, "waiting_user", {"reason": "choose", "title": step["title"], "items": items, "handled": handled,
                                                                   "min": step.get("min", 0), "max": step.get("max", min(25, len(items) or 1))})
            return _wait(run, "waiting_user")
        elif kind == "ask":
            param = next(p for p in definition["parameters"] if p["name"] == step["param"])
            if _has_value(run, param):
                put_cp(uid, run["id"], path, kind, "done"); continue
            put_cp(uid, run["id"], path, kind, "waiting_user", {"reason": "ask", "param": param["name"], "label": param["label"], "paramKind": param["kind"], "paramType": param["type"]})
            return _wait(run, "waiting_user")
        elif kind == "foreach":
            items = run["outputs"].get(step["over"]["list"]) if "list" in step["over"] else step["over"]["literal"]
            for index, item in enumerate(items or []):
                item_path = f"{path}[{index}]"
                item_cp = get_cp(uid, run["id"], item_path)
                if item_cp and item_cp["status"] in ("done", "skipped", "failed", "needs_check"):
                    continue
                inner_vars = {**vars_, step["as"]: item}
                key = render_text(step["dedupe"], make_context(run, definition, inner_vars)) if step.get("dedupe") else None
                if key and ledger_status(uid, workflow["id"], key) in ("done", "needs_check"):
                    put_cp(uid, run["id"], item_path, "item", "skipped", {"reason": "already_handled", "key": key, "item": item}); continue
                if not item_cp:
                    put_cp(uid, run["id"], item_path, "item", "running", {"key": key, "item": item})
                outcome = await _walk(uid, run, workflow, step["steps"], item_path + ".", inner_vars, item_path, True)
                if outcome == "wait":
                    return "wait"
                put_cp(uid, run["id"], item_path, "item", outcome, {"key": key, "item": item})
                if key:
                    ledger_put(uid, workflow["id"], key, outcome, run["id"])
            put_cp(uid, run["id"], path, kind, "done")
        elif kind == "if":
            if not _condition(run, step["when"]):
                put_cp(uid, run["id"], path, kind, "skipped"); continue
            outcome = await _walk(uid, run, workflow, step["steps"], path + ".", vars_, scope_key, in_item)
            if outcome == "wait":
                return "wait"
            if outcome != "done":
                return outcome
            put_cp(uid, run["id"], path, kind, "done")
    return "done"


async def _adapter_step(uid, run, workflow, step, path, vars_, scope_key, cp):
    adapter = ADAPTERS[step["capability"]]
    ctx = ExecContext(uid, run, workflow["definition"], path, vars_, scope_key, cp)
    status = cp["status"] if cp else None
    if status == "waiting_device":
        return _wait(run, "waiting_device")
    if status == "waiting_user" and not ctx.guidance(cp["data"].get("field")):
        return _wait(run, "waiting_user")
    try:
        if status == "waiting_approval":
            result = await adapter.reconcile(ctx, step, cp)
            if result is None:
                return _wait(run, "waiting_approval")
        else:
            if not adapter.available(uid):
                put_cp(uid, run["id"], path, "step", "failed", {"code": "not_configured"}, f"{step['capability'].title()} isn't set up on this Orbit server.")
                return "failed"
            if run["executed"] >= LIMITS["executedSteps"]:
                raise WorkflowError("too_many_steps", f"A run can execute at most {LIMITS['executedSteps']} steps.", 409)
            run["executed"] += 1
            put_cp(uid, run["id"], path, "step", "running", ctx.checkpoint_data)
            result = await adapter.execute(ctx, step)
    except WorkflowError as error:
        put_cp(uid, run["id"], path, "step", "failed", ctx.checkpoint_data, error.detail["message"])
        return "failed"
    except BrowserError as error:
        put_cp(uid, run["id"], path, "step", "failed", ctx.checkpoint_data, error.detail["message"])
        return "failed"
    data = {**ctx.checkpoint_data, **result.data, "attempt": ctx.attempt}
    if result.output is not None:
        data["output"] = result.output
        if isinstance(result.output, dict) and result.output.get("card"):
            cards = run["state"].setdefault("cards", [])
            cards[:] = [c for c in cards if c["path"] != path] + [{"path": path, **result.output["card"]}]
    if result.code:
        data["code"] = result.code
    if result.status == "done":
        put_cp(uid, run["id"], path, "step", "done", data)
        return "done"
    put_cp(uid, run["id"], path, "step", result.status, data, result.error)
    if result.status.startswith("waiting_"):
        return _wait(run, result.status)
    return result.status


def _has_value(run, param):
    if param["kind"] == "private":
        return bool(run["privateValues"].get(param["name"]))
    return bool(str(run["params"].get(param["name"], "")).strip())


def _condition(run, when):
    value = run["outputs"].get(when["output"])
    count = len(value) if isinstance(value, list) else (1 if value else 0)
    test = when["test"]
    return {"exists": count > 0, "missing": count == 0, "count_gt": count > when.get("value", 0), "count_eq": count == when.get("value", 0)}[test]


def _handled(uid, run, workflow, into, items):
    """Indices of items an upcoming loop would skip because the ledger already has them."""
    definition = workflow["definition"]
    lists = {into} | {s["into"] for s, _ in walk_steps(definition["steps"]) if s["kind"] == "choose" and s["from"] == into}  # a choice passes items on
    loops = [s for s, _ in walk_steps(definition["steps"]) if s["kind"] == "foreach" and s["over"].get("list") in lists and s.get("dedupe")]
    handled = {}
    for index, item in enumerate(items):
        for loop in loops:
            key = render_text(loop["dedupe"], make_context(run, definition, {loop["as"]: item}))
            status = ledger_status(uid, workflow["id"], key)
            if status in ("done", "needs_check"):
                handled[str(index)] = status
    return handled


# ---------- driving runs ----------

async def advance(uid, run_id):
    lock = LOCKS.setdefault(run_id, asyncio.Lock())
    async with lock:
        run = load_run(uid, run_id)
        if run["status"] in TERMINAL or run["status"] == "paused":
            return
        workflow = load_workflow(uid, run["workflow_id"], run["version"])
        # Masks stay until the browser session closes, since filled pages keep showing the values.
        browser_scope.set_private(uid, run_id, list(run["privateValues"].values()))
        token = activity.in_workflow.set(run_id)
        try:
            missing = _missing_values(run, workflow["definition"])
            if missing:
                put_cp(uid, run_id, "_values", "values", "waiting_user", {"reason": "values", "missing": missing})
                _wait(run, "waiting_user")
            else:
                if get_cp(uid, run_id, "_values"):
                    put_cp(uid, run_id, "_values", "values", "done")
                run["status"] = "running"
                outcome = await _walk(uid, run, workflow, workflow["definition"]["steps"], "", {}, "", False)
                if outcome == "done":
                    _finish(uid, run, "completed")
                elif outcome in ("failed", "needs_check"):
                    cause = next((cp["error"] for cp in reversed(checkpoints(uid, run_id)) if cp["status"] in ("failed", "unknown") and cp["error"]), None)
                    if outcome == "failed":
                        _finish(uid, run, "failed", cause or "A step failed.")
                    else:
                        _finish(uid, run, "failed", "A step's outcome is unknown, so nothing was retried. Check it before running again." + (f" ({cause})" if cause else ""))
        except WorkflowError as error:
            _finish(uid, run, "failed", error.detail["message"])
        except Exception:
            LOG.exception("Workflow run %s stopped unexpectedly", run_id)
            _finish(uid, run, "failed", "The run stopped unexpectedly.")
        finally:
            activity.in_workflow.reset(token)
            save_run(uid, run)


def _missing_values(run, definition):
    used = {root for step, _ in walk_steps(definition["steps"]) for root, _ in names(step)}
    asked = {step["param"] for step, _ in walk_steps(definition["steps"]) if step["kind"] == "ask"}
    return [{"name": p["name"], "label": p["label"], "kind": p["kind"], "type": p["type"]}
            for p in definition["parameters"] if p["name"] in used and p["name"] not in asked and not _has_value(run, p)]


def _finish(uid, run, status, reason=None):
    run["status"], run["reason"] = status, reason
    browser_scope.clear_scope(uid, run["id"])
    browser_gateway.clear_run_grants(uid)


def kick(uid, run_id):
    task = asyncio.create_task(advance(uid, run_id))
    _TASKS.add(task); task.add_done_callback(_TASKS.discard)
    return task


async def start_run(uid, workflow, params, timezone, operation_id):
    definition = workflow["definition"]
    public = {p["name"]: p.get("default", "") for p in definition["parameters"] if p["kind"] == "public"}
    for name, value in (params or {}).items():
        param = next((p for p in definition["parameters"] if p["name"] == name), None)
        if param is None or param["kind"] != "public" or param["type"] == "document":
            raise WorkflowError("invalid_parameter", f"{name!r} isn't a public parameter of this workflow.", 422)
        public[name] = str(value)[:2000]
    for param in definition["parameters"]:
        if param["type"] == "document" and param.get("default"):
            public[param["name"]] = param["default"]
    with database() as db:
        prior = db.execute("SELECT id,state FROM workflow_runs WHERE uid=? AND operation_id=?", (uid, operation_id)).fetchone()
        active = db.execute("SELECT id FROM workflow_runs WHERE uid=? AND workflow_id=? AND status NOT IN ('completed','failed','cancelled') ORDER BY created_at DESC LIMIT 1", (uid, workflow["id"])).fetchone()
    fingerprint = digest({"workflow": workflow["id"], "params": public, "timezone": timezone})  # params change during a run, so the start request is kept as a hash
    if prior:
        if json.loads(prior["state"]).get("requestHash", fingerprint) != fingerprint:
            raise WorkflowError("operation_reused", "This request ID was already used for a different run.", 409)
        return prior["id"], False
    if active:
        return active["id"], False
    private = (unseal(workflow["privateSealed"]) or {}) if workflow["privateSealed"] else {}
    run_id, now = str(uuid4()), time.time()
    with database() as db:
        db.execute("INSERT INTO workflow_runs (uid,id,workflow_id,version,operation_id,status,reason,params,private,outputs,state,timezone,executed,waiting_since,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (uid, run_id, workflow["id"], workflow["version"], operation_id, "running", None, json.dumps(public), seal(private) if private else None,
                    "{}", json.dumps({"lastOpen": {}, "cards": [], "requestHash": fingerprint}), timezone, 0, None, now, now))
    if private and seal(private) is None:
        RUN_PRIVATE[(uid, run_id)] = private
    return run_id, True


# ---------- inputs from the assistant, devices and cards ----------

def _waiting(uid, run_id, path, status):
    cp = get_cp(uid, run_id, path)
    if cp is None or cp["status"] != status:
        raise WorkflowError("not_waiting", "The run isn't waiting for that step. Check its status.", 409)
    return cp


def _check_text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise WorkflowError("invalid_output", f"Use text of at most {limit} characters.", 422)
    try:
        screen({"text": value})
    except WorkspaceError:
        raise WorkflowError("content_blocked", "That text contains instruction-like content Orbit won't use.", 422) from None
    return value.strip()


def step_done(uid, run_id, path, output):
    run = load_run(uid, run_id)
    cp = _waiting(uid, run_id, path, "waiting_assistant")
    workflow = load_workflow(uid, run["workflow_id"], run["version"])
    step = _step_by_path(workflow["definition"], path)
    active = browser_scope.get(uid) or {"links": set(), "pages": set()}
    if step["kind"] == "assist":
        value = _check_text(output, step["maxChars"])
    else:
        if not isinstance(output, list) or len(output) > step["max"]:
            raise WorkflowError("invalid_output", f"Return a list of at most {step['max']} items.", 422)
        fields = {f["name"]: f for f in step["fields"]}
        value, dropped = [], 0
        for raw in output:
            if not isinstance(raw, dict) or not set(raw) <= set(fields):
                raise WorkflowError("invalid_output", "Each item may only have the declared fields: " + ", ".join(fields) + ".", 422)
            item = {}
            for name, spec in fields.items():
                if name not in raw or raw[name] in (None, ""):
                    if spec.get("required", spec["type"] == "url"):
                        raise WorkflowError("invalid_output", f"Every item needs {name}.", 422)
                    continue
                item[name] = _typed(raw[name], spec["type"], workflow["definition"], active)
            value.append(item)
        handled = _handled(uid, run, workflow, step["into"], value)
        if handled:
            dropped = len(handled)
            value = [v for i, v in enumerate(value) if str(i) not in handled]
        cp["data"]["dropped"] = dropped
    run["outputs"][step["into"]] = value
    put_cp(uid, run_id, path, step["kind"], "done", {**cp["data"], "count": len(value) if isinstance(value, list) else None})
    browser_scope.clear_scope(uid, run_id)
    run["status"] = "running"
    save_run(uid, run)


def _typed(value, kind, definition, active):
    if kind == "text":
        return _check_text(str(value), 500)
    if kind == "number":
        try:
            number = float(str(value).replace(",", "").strip().lstrip("$€£₹"))
        except ValueError:
            raise WorkflowError("invalid_output", f"{value!r} isn't a number.", 422) from None
        if number != number or abs(number) > 1e12:
            raise WorkflowError("invalid_output", "Numbers must be finite.", 422)
        return number
    if kind == "date":
        try:
            return date.fromisoformat(str(value)[:10]).isoformat()
        except ValueError:
            raise WorkflowError("invalid_output", f"{value!r} isn't a date (YYYY-MM-DD).", 422) from None
    url = validate_navigation(str(value))
    if origin(url) not in definition["scope"]["sites"]:
        raise WorkflowError("unverified_link", "That link isn't on one of this workflow's sites.", 422)
    seen = {link.split("#")[0] for link in active["links"] | active["pages"]}
    if url.split("#")[0] not in seen and str(value).split("#")[0] not in seen:
        raise WorkflowError("unverified_link", "That link didn't appear on the pages read during this step.", 422)
    return url


def _step_by_path(definition, path):
    identifier = path.split(".")[-1]
    return find_step(definition["steps"], identifier)[0]


def answer(uid, run_id, name, value, source):
    run = load_run(uid, run_id)
    workflow = load_workflow(uid, run["workflow_id"], run["version"])
    param = next((p for p in workflow["definition"]["parameters"] if p["name"] == name), None)
    if param is None:
        raise WorkflowError("invalid_parameter", "That parameter doesn't exist.", 422)
    if param["kind"] == "private" or param["type"] == "document":
        if source != "card":
            raise WorkflowError("card_only", "Private values and files are entered on the run card, never in conversation.", 403)
        if param["type"] == "document":
            run["params"][name] = str(value)
        else:
            run["privateValues"] = {**run["privateValues"], name: str(value)[:2000]}
    else:
        run["params"][name] = str(value)[:2000]
    for cp in checkpoints(uid, run_id):
        if cp["status"] == "waiting_user" and cp["data"].get("reason") == "ask" and cp["data"].get("param") == name:
            put_cp(uid, run_id, cp["path"], cp["kind"], "done")
    if run["status"] in WAITING:
        run["status"] = "running"
    save_run(uid, run)


def choose(uid, run_id, path, indices):
    run = load_run(uid, run_id)
    cp = _waiting(uid, run_id, path, "waiting_user")
    if cp["data"].get("reason") != "choose":
        raise WorkflowError("not_waiting", "That step isn't a choice.", 409)
    items, handled = cp["data"]["items"], cp["data"].get("handled", {})
    picked = sorted(set(indices))
    if any(not isinstance(i, int) or not 0 <= i < len(items) or str(i) in handled for i in picked):
        raise WorkflowError("invalid_choice", "Choose items from the list that weren't already handled.", 422)
    if not cp["data"].get("min", 0) <= len(picked) <= cp["data"].get("max", len(items)):
        raise WorkflowError("invalid_choice", f"Choose between {cp['data'].get('min', 0)} and {cp['data'].get('max')} items.", 422)
    workflow = load_workflow(uid, run["workflow_id"], run["version"])
    step = _step_by_path(workflow["definition"], path)
    run["outputs"][step["into"]] = [items[i] for i in picked]
    put_cp(uid, run_id, path, "choose", "done", {**cp["data"], "picked": picked})
    run["status"] = "running"; save_run(uid, run)


def guide(uid, run_id, path, ref, field=None):
    cp = _waiting(uid, run_id, path, "waiting_user")
    if cp["data"].get("reason") != "needs_guidance":
        raise WorkflowError("not_waiting", "That step doesn't need guidance.", 409)
    data = cp["data"]; data.setdefault("guidance", {})["-" if field is None else str(field)] = ref
    put_cp(uid, run_id, path, "step", "waiting_user", data)


def device_result(uid, run_id, path, status, detail=""):
    cp = _waiting(uid, run_id, path, "waiting_device")
    put_cp(uid, run_id, path, "step", "done" if status in ("done", "opening", "opened", "ok", "requires_tap") else "failed", {**cp["data"], "deviceStatus": status}, None if status != "failed" else str(detail)[:300])
    run = load_run(uid, run_id); run["status"] = "running"; save_run(uid, run)


def _release(uid, cp):
    for action in cp["data"].get("actions", []):
        row = browser_store.get(uid, action)
        if row and row["status"] == "pending_approval":
            browser_gateway.reject(uid, action)
    if cp["data"].get("workspaceAction"):
        try:
            from orbit.workspace import gateway as workspace
            workspace.cancel(uid, cp["data"]["workspaceAction"])
        except Exception:
            pass


def cancel(uid, run_id):
    run = load_run(uid, run_id)
    if run["status"] in TERMINAL:
        return
    for cp in checkpoints(uid, run_id):
        if cp["status"].startswith("waiting_"):
            _release(uid, cp)
            put_cp(uid, run_id, cp["path"], cp["kind"], "rejected", cp["data"], "Cancelled.")
    _finish(uid, run, "cancelled", "Cancelled by you.")
    save_run(uid, run)


def skip_item(uid, run_id):
    run = load_run(uid, run_id)
    waiting = [cp for cp in checkpoints(uid, run_id) if cp["status"].startswith("waiting_") and "[" in cp["path"]]
    if not waiting:
        raise WorkflowError("not_waiting", "There's no item waiting to skip.", 409)
    cp = waiting[-1]
    _release(uid, cp)
    put_cp(uid, run_id, cp["path"], cp["kind"], "rejected", cp["data"], "Skipped by you.")
    browser_scope.clear_scope(uid, run_id)
    run["status"] = "running"; save_run(uid, run)


def resume(uid, run_id):
    run = load_run(uid, run_id)
    if run["status"] != "paused":
        raise WorkflowError("not_paused", "This run isn't paused.", 409)
    run["status"], run["reason"] = "running", None
    with database() as db:  # assistant steps start again so their scope is re-established
        db.execute("DELETE FROM workflow_steps WHERE uid=? AND run_id=? AND status='waiting_assistant'", (uid, run_id))
    save_run(uid, run)


# ---------- background maintenance ----------

async def tick():
    now = time.time()
    with database() as db:
        rows = db.execute("SELECT uid, id, status, waiting_since FROM workflow_runs WHERE status IN ('running','waiting_assistant','waiting_device','waiting_user','waiting_approval')").fetchall()
    for row in rows:
        waited = now - (row["waiting_since"] or now)
        limit = {"waiting_assistant": LIMITS["assistantWaitSeconds"], "waiting_device": LIMITS["deviceWaitSeconds"], "waiting_user": LIMITS["userWaitSeconds"]}.get(row["status"])
        if limit and waited > limit:
            run = load_run(row["uid"], row["id"])
            run["status"], run["reason"] = "paused", "Paused while waiting. Tap Continue when you're ready."
            browser_scope.clear_scope(row["uid"], row["id"]); browser_gateway.clear_run_grants(row["uid"])
            save_run(row["uid"], run)
        elif row["status"] in ("waiting_approval", "running"):
            if not (LOCKS.get(row["id"]) and LOCKS[row["id"]].locked()):
                await advance(row["uid"], row["id"])


async def run_ticker():
    """Moves runs on after card approvals and pauses runs that waited too long. ORBIT_WORKFLOW_TICK_SECONDS=0 turns it off (tests)."""
    import os
    interval = float(os.getenv("ORBIT_WORKFLOW_TICK_SECONDS", "3"))
    if interval <= 0:
        return
    while True:
        await asyncio.sleep(interval)
        try:
            await tick()
        except Exception:
            pass


def recover_after_restart():
    with database() as db:
        db.execute("UPDATE workflow_runs SET status='paused', reason='Orbit restarted during this run. Tap Continue to resume where it stopped.' WHERE status IN ('running','waiting_assistant','waiting_device','waiting_user','waiting_approval')")
    browser_scope.ACTIVE.clear()


# ---------- views ----------

def public_run(uid, run_id):
    run = load_run(uid, run_id)
    workflow = load_workflow(uid, run["workflow_id"], run["version"])
    definition = workflow["definition"]
    steps = checkpoints(uid, run_id)
    waiting = next((cp for cp in reversed(steps) if cp["status"].startswith("waiting_")), None)
    private_names = {p["name"] for p in definition["parameters"] if p["kind"] == "private"}
    view = {"id": run["id"], "workflowId": workflow["id"], "workflow": workflow["name"], "version": run["version"], "status": run["status"], "reason": run["reason"],
            "params": {k: v for k, v in run["params"].items() if k not in private_names},
            "private": [{"name": p["name"], "label": p["label"], "set": bool(run["privateValues"].get(p["name"]))} for p in definition["parameters"] if p["kind"] == "private"],
            "outputs": {k: (v[:25] if isinstance(v, list) else v) for k, v in run["outputs"].items()},
            "cards": run["state"].get("cards", []), "createdAt": run["created_at"], "updatedAt": run["updated_at"],
            "steps": [{"path": cp["path"], "kind": cp["kind"], "status": cp["status"], "error": cp["error"], **_public_data(cp)} for cp in steps],
            "waiting": None}
    if waiting:
        view["waiting"] = {"path": waiting["path"], "status": waiting["status"], **_public_data(waiting)}
    return view


def _public_data(cp):
    data = cp["data"]
    keep = {k: data[k] for k in ("type", "instruction", "fields", "max", "maxChars", "allow", "sites", "reason", "title", "items", "handled", "min", "param", "label",
                                 "paramKind", "paramType", "missing", "role", "name", "candidates", "field", "actions", "batch", "workspaceAction", "request", "code", "count", "dropped", "item", "key") if k in data}
    if cp["kind"] == "step" and isinstance(data.get("output"), dict) and not data["output"].get("card"):
        keep["output"] = {k: v for k, v in data["output"].items() if k in ("url", "title", "matches", "reminderId", "done")}
    return keep
