"""Application entry point for Orbit's shared backend."""

import asyncio
from typing import Annotated
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from orbit.accounts import Account, current_account
from orbit.reminders import router as reminders_router


load_dotenv(Path(__file__).resolve().parents[2] / ".env")
from orbit.workspace.api import router as workspace_router
from orbit.workspace.gateway import shutdown as workspace_shutdown
from orbit.browser.api import router as browser_router
from orbit.browser import sessions as browser_sessions, store as browser_store
from orbit.workflows.api import router as workflows_router
from orbit.workflows import engine as workflow_engine, trace as workflow_trace

# Successful actions feed the workflow trace so a session can be saved as a workflow.
workflow_trace.install()

@asynccontextmanager
async def lifespan(app):
    # Browser sessions never survive a restart: clear leftovers before serving.
    browser_sessions.cleanup_orphans()
    browser_store.recover_after_restart()
    workflow_engine.recover_after_restart()
    browser_sessions.MANAGER.start_reaper()
    ticker = asyncio.create_task(workflow_engine.run_ticker())
    yield
    ticker.cancel()
    with suppress(asyncio.CancelledError):
        await ticker
    await browser_sessions.MANAGER.shutdown()
    await workspace_shutdown()

app = FastAPI(title="Orbit API", version="0.2.0", lifespan=lifespan)
app.include_router(workspace_router)
app.include_router(reminders_router)
app.include_router(browser_router)
app.include_router(workflows_router)
# Local development can use web clients on localhost or the LAN.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.get("/")
def index() -> dict[str, str]:
    return {"app": "orbit", "docs": "/docs", "health": "/api/health"}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "orbit"}


@app.get("/api/me", response_model=Account)
def me(account: Annotated[Account, Depends(current_account)], response: Response) -> Account:
    response.headers["Cache-Control"] = "no-store"
    return account
