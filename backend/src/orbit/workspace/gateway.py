import asyncio
import base64
from email import policy
from email.parser import BytesParser
import hashlib
import json
import re
import time
from uuid import uuid4
from orbit import activity
from urllib.parse import urlsplit
from jsonschema import Draft202012Validator, ValidationError, SchemaError
from mcp.types import ElicitResult
from orbit import confirmations, limiter
from . import transport, understand
from .screening import screen
from .config import SERVICES, WorkspaceError, ready, seal, unseal
from .store import database, connection, connections, resolve_connection, action, public_action

PROCESS_ID = str(uuid4())
SEND_TOOL = "gmail.send"
_jobs = set()
_answers = {}

def canonical(value): return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
def digest(value): return hashlib.sha256(canonical(value).encode()).hexdigest()

def validate_schema(schema, arguments):
    def check(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in ("$ref","$dynamicRef") and (not isinstance(item,str) or not item.startswith("#")):
                    raise WorkspaceError("unsupported_schema", "This tool needs an unsupported external schema reference.")
                check(item)
        elif isinstance(value,list):
            for item in value: check(item)
    try:
        if len(canonical(schema)) > 128000: raise WorkspaceError("unsupported_schema","This tool schema is too large.")
        check(schema); Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(arguments)
    except (ValidationError,SchemaError,RecursionError,ValueError): raise WorkspaceError("invalid_arguments", "The arguments don’t match the Google tool’s current schema. Discover the tool and review its fields again.",422)

def is_read(service, tool):
    names = SERVICES[service]["readTools"]
    return (tool.name in names or tool.name in [f"{service}.{name}" for name in names]) and not (tool.annotations and tool.annotations.readOnlyHint is False)

from . import catalog_cache
from .catalog_cache import invalidate
async def cached_catalog(uid, connection_id, service, fresh=False):
    hit = None if fresh else catalog_cache.get(uid, connection_id, service)
    if hit is not None: return hit
    tools = await transport.catalog(uid, connection_id, service)
    catalog_cache.put(uid, connection_id, service, tools)
    return tools
async def get_tool(uid, row, service, name, fresh=False):
    """Cached for up to 10 minutes. A tool missing from the cache is looked up again before we say it doesn't exist."""
    for attempt in ((fresh,) if fresh else (False, True)):
        for tool in await cached_catalog(uid, row["id"], service, fresh=attempt):
            if tool.name == name: return tool
    raise WorkspaceError("tool_missing", "Google does not expose that tool. Discover the service’s available tools first.",404)

async def tools(uid, service, identifier, name=None):
    row = resolve_connection(uid,service,identifier)
    values = await cached_catalog(uid,row["id"],service)
    selected = [value for value in values if value.name == name] if name else values
    if name and not selected: raise WorkspaceError("tool_missing", "Google does not expose that tool. Discover available tools first.",404)
    for tool in selected:
        screen({"description":tool.description,"schema":tool.inputSchema})
    return {"status":"ok","service":service,"connectionId":row["id"],"account":row["email"],"tools":[{
        "name":tool.name,"description":(tool.description or "")[:3000],"readOnly":is_read(service,tool),"requiresReview":not is_read(service,tool),
        **({"inputSchema":tool.inputSchema} if name else {})
    } for tool in selected],"message":"Request tools with toolName to get the exact input schema.","untrustedData":True}

def preview(service, arguments, account=None):
    result = {"arguments":arguments}
    if service == "chat" and isinstance(arguments.get("messageText"),str):
        result["chatPreview"]={"conversationId":arguments.get("conversationId"),"threadId":arguments.get("threadId"),"text":arguments["messageText"]}
    if service == "gmail" and isinstance(arguments.get("subject"),str) and isinstance(arguments.get("body"),str) and "raw" not in arguments:
        result["emailPreview"]={"from":account or "","to":", ".join(arguments.get("to") or []),"cc":", ".join(arguments.get("cc") or []),"bcc":"","subject":arguments["subject"],"body":arguments["body"],"attachments":[]}
    if service != "gmail": return result
    def visit(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key == "raw" and isinstance(item,str):
                    try:
                        raw=base64.urlsafe_b64decode(item+"="*(-len(item)%4))
                        if len(raw)>131072: raise ValueError()
                        email=BytesParser(policy=policy.default).parsebytes(raw)
                        if email.defects or not email.get("To") or not email.get("Subject"): raise ValueError()
                        body=email.get_body(preferencelist=("plain","html"))
                        result["emailPreview"]={"from":str(email.get("From","")),"to":str(email.get("To","")),"cc":str(email.get("Cc","")),"bcc":str(email.get("Bcc","")),"subject":str(email.get("Subject","")),"body":body.get_content() if body else "","attachments":[part.get_filename() for part in email.iter_attachments()]}
                    except Exception: raise WorkspaceError("preview_unavailable", "This encoded email cannot be previewed. Prepare a readable message before requesting approval.")
                else: visit(item)
        elif isinstance(value,list):
            for item in value: visit(item)
    visit(arguments)
    return result

def change_summary(service, tool, payload):
    """One sentence for a Google write: the question the assistant asks, its line in a group of changes, and what it is told afterwards."""
    chat, mail = payload.get("chatPreview"), payload.get("emailPreview")
    if chat: summary = f"Post this message in {chat.get('conversation') or 'Google Chat'}."
    elif mail and "draft" in tool.name: summary = f"Create a Gmail draft to {mail['to']} with the subject “{mail['subject'][:80]}”."
    else: summary = (understand.summary(service, tool, payload["arguments"], payload.get("fileName")) if transport.mode() == "rest" and service in understand.ALIASES else None) or f"Run {SERVICES[service]['label']}’s {tool.name.split('.')[-1].replace('_', ' ')}."
    return summary
def approval_prompt(service, tool, payload):
    """What the assistant asks aloud for a Google write; the user's own yes or no is matched on their device."""
    return confirmations.prompt("single", summary=change_summary(service, tool, payload))
async def invoke(uid, request, extra_preview=None):
    row = resolve_connection(uid,request.service,request.connectionId)
    arguments = request.arguments
    fingerprint=digest({"connection":row["id"],"service":request.service,"tool":request.toolName,"arguments":arguments})
    with database() as db: old=db.execute("SELECT * FROM workspace_actions WHERE uid=? AND operation_id=?",(uid,str(request.operationId))).fetchone()
    if old:
        if old["request_hash"]!=fingerprint: raise WorkspaceError("operation_reused","This request ID was already used for different arguments.",409)
        return {"status":"task","action":reconcile(old)}
    tool=await get_tool(uid,row,request.service,request.toolName)
    arguments,file_name=await understand.arguments(uid,row,request.service,tool,arguments)
    try: validate_schema(tool.inputSchema,arguments)
    except WorkspaceError as error:
        if error.detail["code"]!="invalid_arguments" or transport.mode()!="rest": raise
        raise WorkspaceError("invalid_arguments",error.detail["message"]+" "+understand.fields(tool),422) from None
    screen(arguments)
    read=is_read(request.service,tool)
    payload=preview(request.service,arguments,row["email"])
    if request.service=="drive" and not read and transport.mode()=="rest":
        # The review card names the files a Drive change touches; part of the reviewed payload, so the digest covers it.
        try: payload["driveTargets"]=await transport.rest.describe_drive_target(uid,row["id"],arguments)
        except Exception: payload["driveTargets"]={}
    if file_name: payload["fileName"]=file_name
    if extra_preview: payload.update(extra_preview)
    if not read:
        payload["summary"]=change_summary(request.service,tool,payload)
        payload["approvalPrompt"]=approval_prompt(request.service,tool,payload)
    screen(payload)
    identifier=str(uuid4()); now=time.time(); schema_hash=digest(tool.inputSchema)
    binding=digest({"connection":row["id"],"revision":row["revision"],"service":request.service,"tool":tool.name,"arguments":arguments,"schema":schema_hash})
    with database() as db:
        try:
            db.execute("INSERT INTO workspace_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,?,?,?,?)",(uid,identifier,str(request.operationId),fingerprint,row["id"],row["revision"],request.service,tool.name,seal(payload),schema_hash,binding,int(read),"executing" if read else "pending",PROCESS_ID if read else None,now,now,now+600))
        except Exception:
            existing=db.execute("SELECT * FROM workspace_actions WHERE uid=? AND operation_id=?",(uid,str(request.operationId))).fetchone()
            if existing and existing["request_hash"]==fingerprint: return {"status":"task","action":reconcile(existing)}
            raise
    activity.record(uid,"google","call",{"service":request.service,"connectionId":row["id"],"toolName":tool.name,"sealedArguments":seal(arguments)},"read" if read else "consequential","ok",identifier)
    if read:
        task=launch(uid,identifier)
        try: await asyncio.wait_for(asyncio.shield(task),timeout=18)
        except asyncio.TimeoutError: pass
    return {"status":"task","action":reconcile(action(uid,identifier))}

def launch(uid, identifier):
    with database() as db: db.execute("UPDATE workspace_actions SET process_id=?,updated_at=? WHERE uid=? AND id=? AND status='executing'",(PROCESS_ID,time.time(),uid,identifier))
    task=asyncio.create_task(run(uid,identifier)); _jobs.add(task); task.add_done_callback(_jobs.discard)
    return task

def reconcile(row):
    now=time.time(); status=row["status"]
    if status=="pending" and row["expires_at"]<now: status="expired"
    elif status in ("executing","confirmation_required") and row["process_id"]!=PROCESS_ID: status="unknown"
    elif status=="sending_scheduled" and row["process_id"]!=PROCESS_ID: status="cancelled"  # the undo timer died with the server: nothing was sent
    elif status=="sending" and row["process_id"]!=PROCESS_ID: status="unknown"
    if status!=row["status"]:
        with database() as db: db.execute("UPDATE workspace_actions SET status=?,updated_at=? WHERE uid=? AND id=? AND status=?",(status,now,row["uid"],row["id"],row["status"]))
        row=action(row["uid"],row["id"])
    return public_action(row)

def record_via(uid, identifier, key, via):
    """Notes how the user decided (card, voice or typed) next to the sealed action. It never feeds the digest."""
    with database() as db:
        row=db.execute("SELECT payload FROM workspace_actions WHERE uid=? AND id=?",(uid,identifier)).fetchone()
        if row: db.execute("UPDATE workspace_actions SET payload=? WHERE uid=? AND id=?",(seal({**unseal(row["payload"]),key:via}),uid,identifier))
async def approve(uid, identifier, binding, via="card"):
    confirmations.check_via(via)
    row=action(uid,identifier)
    if row["digest"]!=binding: raise WorkspaceError("review_changed","This review doesn’t match the saved action.",409)
    if row["status"]!="pending": return {"status":"task","action":reconcile(row)}
    if row["expires_at"]<time.time(): return {"status":"task","action":reconcile(row)}
    account=connection(uid,row["connection_id"])
    if account["revision"]!=row["connection_revision"]: raise WorkspaceError("connection_changed","The Google account connection changed. Prepare a new review.",409)
    if row["tool"]==SEND_TOOL:
        from . import gmail_send
        return await gmail_send.approve(uid,row,via)
    # The approval-time schema check never trusts the cache.
    tool=await get_tool(uid,account,row["service"],row["tool"],fresh=True)
    if digest(tool.inputSchema)!=row["schema_hash"]: invalidate(uid,account["id"]); raise WorkspaceError("tool_changed","Google changed this tool’s fields. Prepare a new review.",409)
    with database() as db:
        changed=db.execute("UPDATE workspace_actions SET status='executing',process_id=?,updated_at=? WHERE uid=? AND id=? AND status='pending' AND expires_at>?",(PROCESS_ID,time.time(),uid,identifier,time.time())).rowcount
    if changed: record_via(uid,identifier,"approvedVia",via); launch(uid,identifier)
    return {"status":"task","action":reconcile(action(uid,identifier))}

def cancel(uid, identifier, via="card"):
    confirmations.check_via(via)
    row=action(uid,identifier)
    if row["status"]=="confirmation_required":
        future=_answers.get((uid,identifier))
        if future and not future.done(): future.set_result(("decline",None)); record_via(uid,identifier,"decidedVia",via); return {"status":"task","action":public_action(row)}
    if row["status"]=="sending_scheduled" and row["tool"]==SEND_TOOL:
        from . import gmail_send
        return gmail_send.undo(uid,identifier,via)
    if row["status"]!="pending": raise WorkspaceError("already_started","This task has already started. Its result must be checked before trying again.",409)
    with database() as db: db.execute("UPDATE workspace_actions SET status='cancelled',updated_at=? WHERE uid=? AND id=? AND status='pending'",(time.time(),uid,identifier))
    record_via(uid,identifier,"decidedVia",via)
    return {"status":"task","action":public_action(action(uid,identifier))}

async def elicit(uid, identifier, params):
    value=params.model_dump(mode="json",by_alias=True,exclude_none=True)
    screen(value)
    value["challengeId"]=str(uuid4())
    mode=value.get("mode","form")
    if mode=="url":
        url=urlsplit(value["url"])
        if url.scheme!="https" or url.port not in (None,443) or url.hostname not in ("accounts.google.com","myaccount.google.com","workspace.google.com","console.cloud.google.com") or url.username or url.password:
            raise WorkspaceError("confirmation_unavailable","Google requested a confirmation URL that this Orbit version cannot open safely.")
    else:
        schema=value.get("requestedSchema",{})
        properties=schema.get("properties",{})
        if len(properties)>8 or any(re.search(r"password|secret|token|credential|api.?key|authorization",key,re.I) for key in properties):
            raise WorkspaceError("confirmation_unavailable","This confirmation requests unsupported or secret fields. Use Google’s account authorization flow instead.")
        if any(item.get("type") not in ("string","boolean","number","integer") for item in properties.values()):
            raise WorkspaceError("confirmation_unavailable","This Google confirmation form isn’t supported yet.")
    future=asyncio.get_running_loop().create_future(); _answers[(uid,identifier)]=future
    with database() as db: db.execute("UPDATE workspace_actions SET status='confirmation_required',confirmation=?,updated_at=? WHERE uid=? AND id=? AND process_id=?",(seal(value),time.time(),uid,identifier,PROCESS_ID))
    try:
        choice, content=await asyncio.wait_for(future,timeout=240)
        with database() as db: db.execute("UPDATE workspace_actions SET status='executing',confirmation=NULL,updated_at=? WHERE uid=? AND id=? AND process_id=?",(time.time(),uid,identifier,PROCESS_ID))
        return ElicitResult(action=choice,content=content)
    finally: _answers.pop((uid,identifier),None)

def confirm(uid, identifier, choice, content, challenge_id, via="card"):
    confirmations.check_via(via)
    row=action(uid,identifier)
    if row["status"]!="confirmation_required" or row["process_id"]!=PROCESS_ID: raise WorkspaceError("confirmation_expired","This Google confirmation is no longer waiting.",409)
    value=unseal(row["confirmation"])
    if value.get("challengeId") != challenge_id: raise WorkspaceError("confirmation_changed","Google’s confirmation changed. Review the current form.",409)
    if choice=="accept" and value.get("mode","form")=="form": validate_schema(value["requestedSchema"],content or {})
    future=_answers.get((uid,identifier))
    if future is None or future.done(): raise WorkspaceError("confirmation_expired","This Google confirmation expired. Check the task result.",409)
    future.set_result((choice,content if value.get("mode","form")=="form" else None))
    record_via(uid,identifier,"decidedVia",via)
    return {"status":"task","action":public_action(row)}

async def run(uid, identifier):
    row=action(uid,identifier)
    try:
        account=connection(uid,row["connection_id"])
        if account["revision"]!=row["connection_revision"]: raise WorkspaceError("connection_changed","The selected Google account changed before execution.",409)
        async def callback(context, params): return await elicit(uid,identifier,params)
        async def attempt(): return await asyncio.wait_for(transport.call(uid,row["connection_id"],row["service"],row["tool"],unseal(row["payload"])["arguments"],callback),timeout=300)
        if row["read_only"]: result=await limiter.read_with_retry("google",attempt)  # one bounded retry for reads only
        else:
            async with limiter.approved("google",uid,row["connection_id"]): result=await attempt()  # approved changes are never retried
        value=transport.public_result(result)
        status="failed" if value["isError"] else "succeeded"
        if status=="succeeded":
            # A display view (mail, events, chat, text, cells) so the card doesn't show raw JSON; see views.py.
            from . import views
            try: shown=views.build(uid,row["connection_id"],row["service"],row["tool"],value.get("structuredContent"),unseal(row["payload"]).get("fileName"))
            except WorkspaceError: shown=None  # screening refused the shaped view: the card keeps the raw data
            if shown: value={**value,"view":shown}
        if status=="failed" and row["service"]=="chat" and re.search(r"chat app|app (?:is )?not (?:configured|found)|no app|configure.{0,20}app",json.dumps(value.get("content",[])),re.I):
            value={**value,"code":"chat_app_missing","message":"Google Chat needs a Chat app configured for this project before Orbit can post. Nothing was posted. Add it in Google Cloud, then try again."}
    except asyncio.CancelledError:
        status="unknown"; value={"message":"The server stopped while this task was in flight. Check Google before retrying."}
    except Exception as error:
        known = isinstance(error,WorkspaceError) and error.detail["code"] in ("connection_missing","connection_changed","reconnect_required","google_access_required","scope_required","not_configured","rate_limited")
        status="failed" if row["read_only"] or known else "unknown"
        message=error.detail["message"] if isinstance(error,WorkspaceError) else "No Google result was confirmed. Check the service before retrying this task."
        value={"message":message}
    with database() as db: db.execute("UPDATE workspace_actions SET status=?,result=?,confirmation=NULL,updated_at=? WHERE uid=? AND id=? AND process_id=?",(status,seal(value),time.time(),uid,identifier,PROCESS_ID))

async def shutdown():
    jobs=list(_jobs)
    for task in jobs: task.cancel()
    if jobs: await asyncio.gather(*jobs,return_exceptions=True)
