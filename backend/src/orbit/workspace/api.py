import time
from html import escape
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from orbit.accounts import Account, current_account
from orbit.confirmations import Via
from . import auth, files, gateway, gmail_send, intents, transport
from .config import SERVICES, WorkspaceError, ready, unseal
from .store import action, database, connections, connection, disclosure_accepted

router=APIRouter(prefix="/api",tags=["Google Workspace MCP"])
Owner=Annotated[Account,Depends(current_account)]
Service=Literal["gmail","chat","calendar","docs","sheets","drive"]
class Model(BaseModel): model_config=ConfigDict(extra="forbid")
class Connect(Model):
    services: list[Service]=Field(min_length=1,max_length=len(SERVICES))  # every configured service at once
    connectionId: str|None=Field(default=None,max_length=128)
    label: str=Field(default="",max_length=80)
class Label(Model): label: str=Field(min_length=1,max_length=80)
class ToolRequest(Model):
    operation: Literal["status","connections","tools","call","task","intent"]
    intent: str|None=Field(default=None,max_length=40,pattern=r"^[a-z]+\.[a-z_]+$")
    params: dict[str,Any]=Field(default_factory=dict)
    service: Service|None=None
    connectionId: str|None=Field(default=None,max_length=128)
    toolName: str|None=Field(default=None,max_length=200,pattern=r"^[A-Za-z0-9_.:-]+$")
    taskId: UUID|None=None
    arguments: dict[str,Any]=Field(default_factory=dict)
    operationId: UUID=Field(default_factory=uuid4)
    @model_validator(mode="after")
    def operation_fields(self):
        if self.operation in ("tools","call") and self.service is None: raise ValueError("Choose a Google service.")
        if self.operation=="call" and not self.toolName: raise ValueError("Choose a discovered Google tool.")
        if self.operation=="task" and self.taskId is None: raise ValueError("Choose a returned task ID.")
        if self.operation=="intent" and not self.intent: raise ValueError("Choose an intent.")
        try:
            if len(gateway.canonical(self.params).encode())>160000: raise ValueError("Parameters are too large.")
            if len(gateway.canonical(self.arguments).encode())>64000: raise ValueError("Arguments are too large.")
        except (RecursionError,TypeError): raise ValueError("Invalid tool arguments.")
        return self
class Disclosure(Model): version: str=Field(max_length=64)
class Approval(Model):
    digest: str=Field(min_length=64,max_length=64,pattern=r"^[0-9a-f]+$")
    via: Via="card"  # how the user said yes: the card button, or their own spoken or typed answer
class Decision(Model): via: Via="card"
class Confirmation(Model):
    challengeId: UUID
    choice: Literal["accept","decline","cancel"]
    content: dict[str,Any]|None=None
    via: Via="card"
    @model_validator(mode="after")
    def bounded(self):
        if len(gateway.canonical(self.content))>20000: raise ValueError("Confirmation is too large.")
        return self

def status(uid):
    configured=ready(); notice=intents.CONFIG["disclosure"]
    return {"status":"ok","configured":configured,"disclosure":{**notice,"accepted":disclosure_accepted(uid,notice["version"])},"services":[{"id":name,"label":value["label"],"configured":configured,"preview":transport.mode()=="mcp" and bool(value.get("endpoint"))} for name,value in SERVICES.items()],
            "connections":connections(uid),"message":"Choose a Google account for the task." if configured else "Google services aren’t set up for this Orbit installation yet. Add the server configuration to connect accounts."}

@router.get("/workspace/status")
def workspace_status(owner: Owner,response: Response): response.headers["Cache-Control"]="no-store"; return status(owner.uid)
@router.get("/google/connections")
def list_connections(owner: Owner,response: Response): response.headers["Cache-Control"]="no-store"; return status(owner.uid)
@router.post("/google/connect")
def connect(body: Connect,owner: Owner):
    if not disclosure_accepted(owner.uid,intents.CONFIG["disclosure"]["version"]): raise WorkspaceError("disclosure_required","Read and accept the Google content notice before connecting an account.",403)
    return auth.start(owner.uid,body.services,body.connectionId,body.label)
@router.post("/google/disclosure")
def accept_disclosure(body: Disclosure,owner: Owner):
    notice=intents.CONFIG["disclosure"]
    if body.version!=notice["version"]: raise WorkspaceError("disclosure_changed","This notice has changed. Review the current version.",409)
    with database() as db: db.execute("INSERT INTO google_disclosures VALUES (?,?,?) ON CONFLICT(uid) DO UPDATE SET version=excluded.version,accepted_at=excluded.accepted_at",(owner.uid,body.version,time.time()))
    return status(owner.uid)
@router.post("/google/connections/{identifier}/disconnect")
def disconnect(identifier: UUID,owner: Owner): return auth.disconnect(owner.uid,str(identifier))
@router.post("/google/connections/{identifier}/label")
def label(identifier: UUID,body: Label,owner: Owner):
    connection(owner.uid,str(identifier)); value=body.label.strip()
    if not value: raise WorkspaceError("invalid_label","Enter an account label.")
    with database() as db: db.execute("UPDATE google_connections SET label=?,revision=revision+1 WHERE uid=? AND id=?",(value,owner.uid,str(identifier)))
    gateway.invalidate(owner.uid,str(identifier))
    return status(owner.uid)

@router.get("/google/oauth/callback",response_class=HTMLResponse,include_in_schema=False)
async def callback(state: str=Query(max_length=512),code: str|None=Query(default=None,max_length=8192),error: str|None=Query(default=None,max_length=300)):
    try: await auth.exchange_code(code,state,error); message="Google account connected. Return to Orbit to continue."
    except WorkspaceError as failure: message=failure.detail["message"]
    return HTMLResponse("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'><title>Orbit Google connection</title><h1>Orbit</h1><p>"+escape(message)+"</p>",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'"})

@router.post("/workspace/tool")
async def tool(body: ToolRequest,owner: Owner,response: Response):
    response.headers["Cache-Control"]="no-store"
    if body.operation in ("status","connections"): return status(owner.uid)
    if not ready(): raise WorkspaceError("not_configured","Google services aren’t set up for this Orbit installation yet.",503)
    if body.operation=="task": return {"status":"task","action":gateway.reconcile(gateway.action(owner.uid,str(body.taskId)))}
    if body.operation=="intent": return await intents.run(owner.uid,body)
    if body.operation=="tools": return await gateway.tools(owner.uid,body.service,body.connectionId,body.toolName)
    return await gateway.invoke(owner.uid,body)

class FilePreview(Model):
    source: Literal["drive","gmail"]
    connectionId: str|None=Field(default=None,max_length=200)
    fileId: str|None=Field(default=None,max_length=300,pattern=r"^[A-Za-z0-9_-]+$")
    messageId: str|None=Field(default=None,max_length=64,pattern=r"^[A-Za-z0-9_-]+$")
    attachmentId: str|None=Field(default=None,max_length=1024,pattern=r"^[A-Za-z0-9_-]+$")
@router.post("/files/preview")
async def file_preview(body: FilePreview, owner: Owner, response: Response):
    """A card control (Gmail attachment chip) asks for a preview of one of the user's own files."""
    response.headers["Cache-Control"]="no-store"
    return {"status":"ok","preview":await files.prepare(owner.uid,body)}
@router.get("/files/preview/{identifier}")
async def file_preview_content(identifier: str, owner: Owner):
    """The preview's content for its card only: bytes for images and PDFs, a rich-text document for text kinds."""
    value, media = await files.content(owner.uid, identifier)
    headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; sandbox","Content-Disposition":"inline"}
    if media is None: return JSONResponse(value, headers=headers)
    return Response(content=value, media_type=media, headers=headers)
@router.get("/workspace/actions")
def actions(owner: Owner,response: Response):
    response.headers["Cache-Control"]="no-store"
    if not ready(): return {"actions":[]}
    with database() as db: rows=db.execute("SELECT * FROM workspace_actions WHERE uid=? AND status IN ('pending','executing','confirmation_required','unknown','sending_scheduled','sending') ORDER BY created_at DESC LIMIT 30",(owner.uid,)).fetchall()
    return {"actions":[gateway.reconcile(row) for row in rows]}
@router.get("/workspace/actions/{identifier}")
async def get_action(identifier: UUID,owner: Owner,response: Response):
    response.headers["Cache-Control"]="no-store"
    row=action(owner.uid,str(identifier))
    if row["status"]=="unknown" and row["tool"]==gateway.SEND_TOOL and not (row["result"] and unseal(row["result"]).get("checkedAt")):
        try: return await gmail_send.check_gmail(owner.uid,str(identifier))  # one automatic look in Gmail the first time an uncertain send is read
        except WorkspaceError: pass
    return {"status":"task","action":gateway.reconcile(gateway.action(owner.uid,str(identifier)))}
@router.post("/workspace/actions/{identifier}/approve")
async def approve(identifier: UUID,body: Approval,owner: Owner): return await gateway.approve(owner.uid,str(identifier),body.digest,body.via)
@router.post("/workspace/actions/{identifier}/check")
async def check_send(identifier: UUID,owner: Owner): return await gmail_send.check_gmail(owner.uid,str(identifier))
@router.post("/workspace/actions/{identifier}/cancel")
async def cancel(identifier: UUID,owner: Owner,body: Decision|None=None): return gateway.cancel(owner.uid,str(identifier),body.via if body else "card")
@router.post("/workspace/actions/{identifier}/confirm")
async def confirm(identifier: UUID,body: Confirmation,owner: Owner): return gateway.confirm(owner.uid,str(identifier),body.choice,body.content,str(body.challengeId),body.via)
