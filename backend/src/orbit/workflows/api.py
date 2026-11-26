import base64
import copy
import json
import os
import time
from typing import Annotated, Any
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Response
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from orbit import confirmations
from orbit.accounts import Account, current_account
from orbit.confirmations import Via
from . import draft as drafts, engine, trace
from .adapters import ADAPTERS
from .config import LIMITS, SETTINGS, WorkflowError, canonical, documents_root, seal, unseal
from .store import database

router = APIRouter(prefix="/api/workflows", tags=["Saved workflows"])
Owner = Annotated[Account, Depends(current_account)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftRequest(Model):
    name: str = Field(min_length=1, max_length=80)
    since: float | None = None


class Changes(Model):
    expectedRevision: int = Field(ge=1)
    changes: list[dict[str, Any]] = Field(min_length=1, max_length=40)


class Save(Model):
    digest: str = Field(min_length=64, max_length=64)
    via: Via = "card"  # how the user said yes: the card button, or their own spoken or typed answer


class Decision(Model): via: Via = "card"
class Name(Model):
    name: str = Field(min_length=1, max_length=80)


class RunRequest(Model):
    workflow: str = Field(min_length=1, max_length=120)
    params: dict[str, str] = Field(default_factory=dict)
    timezone: str = Field(default="UTC", max_length=64)
    operationId: UUID = Field(default_factory=uuid4)
    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        try: ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as error: raise ValueError("Use a valid IANA timezone.") from error
        return value


class StepDone(Model):
    path: str = Field(min_length=1, max_length=200)
    output: Any
    operationId: UUID = Field(default_factory=uuid4)


class Answer(Model):
    param: str = Field(min_length=1, max_length=32)
    value: str = Field(max_length=2000)


class Values(Model):
    values: dict[str, str] = Field(max_length=20)


class Choice(Model):
    path: str = Field(max_length=200)
    indices: list[int] = Field(max_length=25)


class Guide(Model):
    path: str = Field(max_length=200)
    ref: str = Field(pattern=r"^(f\d{1,4})?e\d{1,7}$")
    field: int | None = Field(default=None, ge=0, le=20)


class DeviceResult(Model):
    path: str = Field(max_length=200)
    status: str = Field(max_length=32)
    detail: str = Field(default="", max_length=300)


class TraceEvent(Model):
    capability: str = Field(pattern=r"^(cards|device)$")
    op: str = Field(max_length=32)
    args: dict[str, Any] = Field(default_factory=dict)


class Document(Model):
    name: str = Field(min_length=1, max_length=120)
    mime: str = Field(max_length=120)
    data: str = Field(max_length=7_200_000)


class Key(Model):
    key: str = Field(min_length=1, max_length=300)


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"


# ---------- drafts ----------

def _draft_row(uid, identifier):
    with database() as db:
        row = db.execute("SELECT * FROM workflow_drafts WHERE uid=? AND id=?", (uid, identifier)).fetchone()
    if row is None:
        raise WorkflowError("not_found", "That draft isn't available. Drafts last one day.", 404)
    return row


def _draft_private(uid, row):
    return (unseal(row["private"]) if row["private"] else None) or drafts.DRAFT_PRIVATE.get((uid, row["id"]), {})


def draft_view(uid, identifier):
    row = _draft_row(uid, identifier)
    definition, scope_ = json.loads(row["definition"]), json.loads(row["trace_scope"])
    private = _draft_private(uid, row)
    errors = drafts.validate(definition, scope_, scope_.get("userSites", []))
    effects = [{"id": s["id"], "capability": s["capability"], "op": s["op"], "effect": ADAPTERS[s["capability"]].classify(s)}
               for s, _ in drafts.walk(definition["steps"]) if s["kind"] == "step"]
    return {"id": row["id"], "workflowId": row["workflow_id"], "revision": row["revision"], "definition": definition,
            "private": [{"name": p["name"], "label": p["label"], "set": p["name"] in private} for p in definition["parameters"] if p["kind"] == "private"],
            "suggestions": json.loads(row["suggestions"]), "errors": errors, "effects": effects, "userSites": scope_.get("userSites", []),
            "digest": drafts.save_digest(definition, private.keys()), "approvalPrompt": confirmations.prompt("workflowSave", name=definition["name"]), "privateStorage": seal({}) is not None}


def _change(uid, identifier, body, source):
    row = _draft_row(uid, identifier)
    if row["revision"] != body.expectedRevision:
        current = draft_view(uid, identifier)
        raise WorkflowError("revision_conflict", "The draft changed. Review the latest version.", 409, current=_masked(current) if source == "model" else current)
    definition, scope_ = json.loads(row["definition"]), json.loads(row["trace_scope"])
    private, suggestions = dict(_draft_private(uid, row)), json.loads(row["suggestions"])
    user_sites = set(scope_.get("userSites", []))
    before = drafts.consequential_ids(definition)
    for change in body.changes:
        if change.get("op") == "set_document":
            with database() as db:
                if db.execute("SELECT 1 FROM workflow_documents WHERE uid=? AND id=?", (uid, str(change.get("documentId")))).fetchone() is None:
                    raise WorkflowError("document_missing", "Choose one of your stored files.", 422)
        definition = drafts.apply_change(copy.deepcopy(definition), change, source, private, user_sites, suggestions)
    if source == "model":
        present = {s["id"] for s, _ in drafts.walk(definition["steps"])}
        if (before & present) - drafts.consequential_ids(definition):
            raise WorkflowError("change_not_allowed", "Only you can remove an approval mark, on the draft card.", 403)
    scope_["userSites"] = sorted(user_sites)
    errors = drafts.validate(definition, scope_, user_sites)
    structural = [e for e in errors if "isn't defined before" not in e]
    if structural and source == "model":
        raise WorkflowError("invalid_draft", "That change makes the workflow invalid: " + "; ".join(structural[:5]), 422)
    sealed = seal(private)
    if private and sealed is None:
        drafts.DRAFT_PRIVATE[(uid, identifier)] = private
    with database() as db:
        db.execute("UPDATE workflow_drafts SET definition=?, trace_scope=?, private=?, revision=revision+1, updated_at=? WHERE uid=? AND id=?",
                   (json.dumps(definition), json.dumps(scope_), sealed, time.time(), uid, identifier))
    return draft_view(uid, identifier)


def _masked(view):
    """What the assistant may see: no private values (they're never in the definition), no digests."""
    return {k: v for k, v in view.items() if k not in ("digest",)}


@router.post("/drafts")
def create_draft(body: DraftRequest, owner: Owner, response: Response):
    _no_store(response)
    return _masked(draft_view(owner.uid, drafts.build(owner.uid, body.name, body.since)))


@router.get("/drafts/{identifier}")
def get_draft(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    return draft_view(owner.uid, str(identifier))


@router.post("/drafts/{identifier}/changes")
def model_changes(identifier: UUID, body: Changes, owner: Owner, response: Response):
    _no_store(response)
    return _masked(_change(owner.uid, str(identifier), body, "model"))


@router.post("/drafts/{identifier}/edit")
def card_changes(identifier: UUID, body: Changes, owner: Owner, response: Response):
    _no_store(response)
    return _change(owner.uid, str(identifier), body, "user")


@router.post("/drafts/{identifier}/save")
def save_draft(identifier: UUID, body: Save, owner: Owner, response: Response):
    _no_store(response)
    uid, view = owner.uid, draft_view(owner.uid, str(identifier))
    if view["errors"]:
        raise WorkflowError("invalid_draft", "Fix these before saving: " + "; ".join(view["errors"][:5]), 422)
    if body.digest != view["digest"]:
        raise WorkflowError("review_changed", "The draft changed since you reviewed it.", 409)
    row = _draft_row(uid, str(identifier))
    private, definition, now = _draft_private(uid, row), view["definition"], time.time()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        clash = db.execute("SELECT id FROM workflows WHERE uid=? AND slug=? AND deleted=0 AND id IS NOT ?", (uid, definition["slug"], row["workflow_id"])).fetchone()
        if clash:
            db.execute("ROLLBACK")
            raise WorkflowError("name_taken", "You already have a workflow with that name. Rename this one first.", 409)
        if row["workflow_id"]:
            workflow_id = row["workflow_id"]
            version = db.execute("SELECT version FROM workflows WHERE uid=? AND id=?", (uid, workflow_id)).fetchone()["version"] + 1
            db.execute("UPDATE workflows SET version=?, name=?, slug=?, private=?, updated_at=?, saved_via=? WHERE uid=? AND id=?", (version, definition["name"], definition["slug"], seal(private), now, body.via, uid, workflow_id))
        else:
            workflow_id, version = str(uuid4()), 1
            db.execute("INSERT INTO workflows (uid,id,slug,name,version,private,deleted,created_at,updated_at,saved_via) VALUES (?,?,?,?,?,?,0,?,?,?)",
                       (uid, workflow_id, definition["slug"], definition["name"], version, seal(private), now, now, body.via))
        db.execute("INSERT INTO workflow_versions (uid,workflow_id,version,definition,created_at) VALUES (?,?,?,?,?)", (uid, workflow_id, version, json.dumps(definition), now))
        db.execute("DELETE FROM workflow_drafts WHERE uid=? AND id=?", (uid, str(identifier)))
        db.execute("COMMIT")
    drafts.DRAFT_PRIVATE.pop((uid, str(identifier)), None)
    return {"status": "saved", "savedVia": body.via, "workflow": describe_workflow(uid, workflow_id), "privateStored": bool(private) and seal(private) is not None}


@router.post("/drafts/{identifier}/discard")
def discard_draft(identifier: UUID, owner: Owner, response: Response, body: Decision | None = None):
    _no_store(response)
    with database() as db:
        db.execute("DELETE FROM workflow_drafts WHERE uid=? AND id=?", (owner.uid, str(identifier)))
    return {"status": "discarded", "decidedVia": body.via if body else "card"}


# ---------- workflows ----------

def describe_workflow(uid, workflow_id):
    workflow = engine.load_workflow(uid, workflow_id)
    with database() as db:
        last = db.execute("SELECT status, created_at FROM workflow_runs WHERE uid=? AND workflow_id=? ORDER BY created_at DESC LIMIT 1", (uid, workflow_id)).fetchone()
    definition = workflow["definition"]
    return {"id": workflow["id"], "name": workflow["name"], "slug": workflow["slug"], "version": workflow["version"], "description": definition.get("description", ""),
            "aliases": definition.get("aliases", []), "scope": definition["scope"], "policy": definition["policy"],
            "parameters": [{k: v for k, v in p.items() if k != "default" or p["kind"] == "public"} for p in definition["parameters"]],
            "steps": definition["steps"], "lastRun": dict(last) if last else None}


def resolve(uid, reference):
    with database() as db:
        rows = db.execute("SELECT id, slug, name FROM workflows WHERE uid=? AND deleted=0", (uid,)).fetchall()
    lowered = reference.strip().lower()
    exact = [r for r in rows if r["id"] == reference or r["slug"] == lowered or r["name"].lower() == lowered]
    if not exact:
        aliases = []
        for r in rows:
            definition = engine.load_workflow(uid, r["id"])["definition"]
            if lowered in [a.lower() for a in definition.get("aliases", [])]:
                aliases.append(r)
        exact = aliases or [r for r in rows if lowered in r["name"].lower()]
    if len(exact) == 1:
        return exact[0]["id"]
    candidates = [{"name": r["name"], "slug": r["slug"]} for r in (exact or rows)]
    raise WorkflowError("choose_workflow" if exact else "not_found", "Which workflow did you mean?" if exact else "No saved workflow has that name.", 409, candidates=candidates)


@router.get("")
def list_workflows(owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        rows = db.execute("SELECT id FROM workflows WHERE uid=? AND deleted=0 ORDER BY updated_at DESC", (owner.uid,)).fetchall()
    return {"workflows": [describe_workflow(owner.uid, r["id"]) for r in rows]}


@router.get("/runs")
def list_runs(owner: Owner, response: Response, active: bool = True):
    _no_store(response)
    with database() as db:
        rows = db.execute("SELECT id FROM workflow_runs WHERE uid=? " + ("AND status NOT IN ('completed','failed','cancelled') " if active else "") + "ORDER BY updated_at DESC LIMIT 10", (owner.uid,)).fetchall()
    return {"runs": [engine.public_run(owner.uid, r["id"]) for r in rows]}


@router.get("/device-steps")
def device_steps(owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        rows = db.execute("SELECT s.run_id, s.path, s.data FROM workflow_steps s JOIN workflow_runs r ON r.uid=s.uid AND r.id=s.run_id WHERE s.uid=? AND s.status='waiting_device' AND r.status='waiting_device'", (owner.uid,)).fetchall()
    return {"steps": [{"runId": r["run_id"], "path": r["path"], "request": json.loads(r["data"]).get("request")} for r in rows]}


@router.get("/documents")
def list_documents(owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        rows = db.execute("SELECT id, name, mime, size, created_at FROM workflow_documents WHERE uid=? ORDER BY created_at DESC", (owner.uid,)).fetchall()
    return {"documents": [dict(r) for r in rows]}


@router.post("/documents")
def add_document(body: Document, owner: Owner, response: Response):
    _no_store(response)
    suffix = SETTINGS["documentTypes"].get(body.mime)
    if not suffix:
        raise WorkflowError("unsupported_file", "Store a PDF, DOCX, PNG or JPEG file.", 422)
    try:
        data = base64.b64decode(body.data, validate=True)
    except ValueError:
        raise WorkflowError("invalid_file", "The file data couldn't be read.", 422) from None
    if not data or len(data) > LIMITS["documentBytes"]:
        raise WorkflowError("file_too_large", "Files can be at most 5 MB.", 422)
    import hashlib
    folder = documents_root() / hashlib.sha256(owner.uid.encode()).hexdigest()[:32]
    folder.mkdir(mode=0o700, exist_ok=True)
    identifier = str(uuid4()); path = folder / (identifier + suffix)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(data)
    name = os.path.basename(body.name).replace("/", "_")[:120] or ("document" + suffix)
    with database() as db:
        db.execute("INSERT INTO workflow_documents (uid,id,name,mime,size,path,created_at) VALUES (?,?,?,?,?,?,?)", (owner.uid, identifier, name, body.mime, len(data), str(path), time.time()))
    return {"id": identifier, "name": name, "mime": body.mime, "size": len(data)}


@router.post("/documents/{identifier}/delete")
def delete_document(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        row = db.execute("SELECT path FROM workflow_documents WHERE uid=? AND id=?", (owner.uid, str(identifier))).fetchone()
        if row:
            try:
                os.remove(row["path"])
            except OSError:
                pass
            db.execute("DELETE FROM workflow_documents WHERE uid=? AND id=?", (owner.uid, str(identifier)))
    return {"status": "deleted"}


@router.post("/trace")
def client_trace(body: TraceEvent, owner: Owner, response: Response):
    _no_store(response)
    trace.record(owner.uid, body.capability, body.op, body.args, "local", "ok", None, source="client")
    return {"status": "recorded"}


@router.get("/{reference}")
def get_workflow(reference: str, owner: Owner, response: Response):
    _no_store(response)
    return describe_workflow(owner.uid, resolve(owner.uid, reference))


@router.post("/{identifier}/edit")
def edit_workflow(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    return draft_view(owner.uid, drafts.from_saved(owner.uid, engine.load_workflow(owner.uid, str(identifier))))


@router.post("/{identifier}/rename")
def rename_workflow(identifier: UUID, body: Name, owner: Owner, response: Response):
    _no_store(response)
    from .config import slugify
    workflow = engine.load_workflow(owner.uid, str(identifier))
    with database() as db:
        db.execute("UPDATE workflows SET name=?, slug=?, updated_at=? WHERE uid=? AND id=?", (body.name, slugify(body.name), time.time(), owner.uid, workflow["id"]))
    return describe_workflow(owner.uid, workflow["id"])


@router.post("/{identifier}/delete")
def delete_workflow(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    engine.load_workflow(owner.uid, str(identifier))
    with database() as db:
        db.execute("UPDATE workflows SET deleted=1, private=NULL, updated_at=? WHERE uid=? AND id=?", (time.time(), owner.uid, str(identifier)))
    return {"status": "deleted"}


@router.get("/{identifier}/ledger")
def ledger(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        rows = db.execute("SELECT key, status, run_id, at FROM workflow_ledger WHERE uid=? AND workflow_id=? ORDER BY at DESC LIMIT 200", (owner.uid, str(identifier))).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/{identifier}/ledger/clear")
def clear_ledger(identifier: UUID, body: Key, owner: Owner, response: Response):
    _no_store(response)
    with database() as db:
        db.execute("DELETE FROM workflow_ledger WHERE uid=? AND workflow_id=? AND key=?", (owner.uid, str(identifier), body.key))
    return {"status": "cleared"}


# ---------- runs ----------

@router.post("/runs/start")
async def start(body: RunRequest, owner: Owner, response: Response):
    _no_store(response)
    workflow = engine.load_workflow(owner.uid, resolve(owner.uid, body.workflow))
    run_id, created = await engine.start_run(owner.uid, workflow, body.params, body.timezone, str(body.operationId))
    await engine.advance(owner.uid, run_id)
    return {"status": "started" if created else "already_running", "run": engine.public_run(owner.uid, run_id)}


@router.get("/runs/{identifier}")
def get_run(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    return engine.public_run(owner.uid, str(identifier))


async def _after(uid, run_id):
    await engine.advance(uid, run_id)
    return engine.public_run(uid, run_id)


@router.post("/runs/{identifier}/step-done")
async def step_done(identifier: UUID, body: StepDone, owner: Owner, response: Response):
    _no_store(response)
    engine.step_done(owner.uid, str(identifier), body.path, body.output)
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/answer")
async def answer(identifier: UUID, body: Answer, owner: Owner, response: Response):
    _no_store(response)
    engine.answer(owner.uid, str(identifier), body.param, body.value, "model")
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/guide")
async def guide(identifier: UUID, body: Guide, owner: Owner, response: Response):
    _no_store(response)
    engine.guide(owner.uid, str(identifier), body.path, body.ref, body.field)
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/cancel")
def cancel(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    engine.cancel(owner.uid, str(identifier))
    return engine.public_run(owner.uid, str(identifier))


@router.post("/runs/{identifier}/values")
async def values(identifier: UUID, body: Values, owner: Owner, response: Response):
    _no_store(response)
    for name, value in body.values.items():
        engine.answer(owner.uid, str(identifier), name, value, "card")
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/choose")
async def choose(identifier: UUID, body: Choice, owner: Owner, response: Response):
    _no_store(response)
    engine.choose(owner.uid, str(identifier), body.path, body.indices)
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/continue")
async def resume(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    engine.resume(owner.uid, str(identifier))
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/skip-item")
async def skip_item(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    engine.skip_item(owner.uid, str(identifier))
    return await _after(owner.uid, str(identifier))


@router.post("/runs/{identifier}/device-result")
async def device_result(identifier: UUID, body: DeviceResult, owner: Owner, response: Response):
    _no_store(response)
    engine.device_result(owner.uid, str(identifier), body.path, body.status, body.detail)
    return await _after(owner.uid, str(identifier))
