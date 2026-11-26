import shutil
from typing import Annotated, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from orbit.accounts import Account, current_account
from orbit.confirmations import Via
from . import gateway
from .config import SETTINGS, BrowserError
from .sessions import MANAGER

router = APIRouter(prefix="/api/browser", tags=["Browser automation"])
Owner = Annotated[Account, Depends(current_account)]
Operation = Literal["start", "status", "navigate", "back", "snapshot", "find", "wait", "tabs", "scroll", "hover", "screenshot", "click", "type", "select", "press", "dialog", "close"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolRequest(Model):
    operation: Operation
    operationId: UUID = Field(default_factory=uuid4)
    url: str | None = Field(default=None, max_length=2048)
    ref: str | None = Field(default=None, max_length=16, pattern=r"^(f\d{1,4})?e\d{1,7}$")
    element: str | None = Field(default=None, max_length=300)
    text: str | None = Field(default=None, max_length=2000)
    submit: bool | None = None
    values: list[str] | None = Field(default=None, max_length=10)
    key: str | None = Field(default=None, max_length=16)
    tabAction: Literal["list", "select", "close"] | None = None
    index: int | None = Field(default=None, ge=0, le=19)
    seconds: float | None = Field(default=None, gt=0, le=10)
    direction: Literal["down", "up", "top", "bottom"] | None = None
    accept: bool | None = None


class Approval(Model):
    digest: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]+$")
    via: Via = "card"  # how the user said yes: the card button, or their own spoken or typed answer


class Decision(Model):
    via: Via = "card"


class ScreenshotPermission(Model):
    allow: bool
    via: Via = "card"


class Grant(Model):
    origin: str = Field(min_length=8, max_length=300)


def _no_store(response: Response):
    response.headers["Cache-Control"] = "no-store"


@router.get("/status")
def status(owner: Owner, response: Response):
    _no_store(response)
    available = shutil.which("npx") is not None
    return {"available": available, "reason": None if available else "Node.js (npx) isn't installed on the Orbit server.",
            "package": f"{SETTINGS['package']}@{SETTINGS['version']}", "notice": SETTINGS["cloudNotice"]}


@router.post("/tool")
async def tool(body: ToolRequest, owner: Owner, response: Response):
    _no_store(response)
    request = body.model_dump(mode="json")
    try:
        return await gateway.tool(owner.uid, request)
    except BrowserError as error:
        # Domain outcomes go back to the model as results; ownership and replay conflicts stay HTTP errors.
        if error.status_code in (400, 422, 503) or error.detail["code"] in ("session_busy", "session_closed"):
            return {"status": error.detail["code"], "message": error.detail["message"]}
        raise


@router.get("/sessions/current")
def current(owner: Owner, response: Response):
    _no_store(response)
    return gateway.current_state(owner.uid)


@router.post("/sessions/{identifier}/grants")
def grant(identifier: UUID, body: Grant, owner: Owner, response: Response):
    _no_store(response)
    return gateway.grant(owner.uid, str(identifier), body.origin)


@router.post("/sessions/{identifier}/screenshots")
def screenshots(identifier: UUID, body: ScreenshotPermission, owner: Owner, response: Response):
    """Card only: let the assistant see screenshots of this browser session."""
    _no_store(response)
    return gateway.allow_screenshots(owner.uid, str(identifier), body.allow, body.via)


@router.post("/sessions/{identifier}/close")
async def close(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    session = MANAGER.get(owner.uid)
    if session and session.id == str(identifier):
        await gateway.close(owner.uid)
    return gateway.current_state(owner.uid)


@router.get("/actions/{identifier}")
def action(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    return gateway.public_action(owner.uid, str(identifier))


@router.post("/actions/{identifier}/approve")
async def approve(identifier: UUID, body: Approval, owner: Owner, response: Response):
    _no_store(response)
    return await gateway.approve(owner.uid, str(identifier), body.digest, None, body.via)


@router.get("/batches/{identifier}")
def batch(identifier: UUID, owner: Owner, response: Response):
    _no_store(response)
    return gateway.public_batch(owner.uid, str(identifier))


@router.post("/batches/{identifier}/approve")
async def approve_batch(identifier: UUID, body: Approval, owner: Owner, response: Response):
    _no_store(response)
    return await gateway.approve_batch(owner.uid, str(identifier), body.digest, None, body.via)


@router.post("/batches/{identifier}/reject")
def reject_batch(identifier: UUID, owner: Owner, response: Response, body: Decision | None = None):
    _no_store(response)
    return gateway.reject_batch(owner.uid, str(identifier), body.via if body else "card")


@router.post("/actions/{identifier}/reject")
async def reject(identifier: UUID, owner: Owner, response: Response, body: Decision | None = None):
    _no_store(response)
    return await gateway.reject_action(owner.uid, str(identifier), None, body.via if body else "card")
