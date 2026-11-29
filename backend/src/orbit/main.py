"""Application entry point for Orbit's shared backend."""

import asyncio
from typing import Annotated
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from orbit import guards
from orbit.accounts import Account, current_account
from orbit.reminders import router as reminders_router


load_dotenv(Path(__file__).resolve().parents[2] / ".env")
from orbit.workspace.api import router as workspace_router
from orbit.workspace.gateway import shutdown as workspace_shutdown
from orbit.notion.api import router as notion_router
from orbit.notion.gateway import shutdown as notion_shutdown
from orbit.github.api import router as github_router
from orbit.github.gateway import shutdown as github_shutdown
from orbit import local_chrome
from orbit.browser.api import router as browser_router
from orbit.browser import sessions as browser_sessions, store as browser_store
from orbit.workflows.api import router as workflows_router
from orbit.devices import router as devices_router
from orbit.maps.api import router as maps_router
from orbit.tasks.api import router as tasks_router
from orbit.device_commands import router as device_commands_router
from orbit.memory import store as memory_store
from orbit.memory.api import conversations as conversations_router, memory as memory_router
from orbit.tasks import engine as task_engine, store as task_store
from orbit.workflows import engine as workflow_engine, trace as workflow_trace

# Successful actions feed the workflow trace so a session can be saved as a workflow.
workflow_trace.install()

@asynccontextmanager
async def lifespan(app):
    # Browser sessions never survive a restart: clear leftovers before serving.
    browser_sessions.cleanup_orphans()
    browser_store.recover_after_restart()
    workflow_engine.recover_after_restart()
    with task_store.database() as db:
        task_store.cleanup(db)
    task_engine.housekeeping()  # expire stale approvals and finish interrupted task executions
    browser_sessions.MANAGER.start_reaper()
    memory_store.housekeeping_all()  # delete conversations that expired while the backend was off
    tickers = [asyncio.create_task(workflow_engine.run_ticker()), asyncio.create_task(memory_store.run_housekeeping())]
    yield
    for ticker in tickers:
        ticker.cancel()
        with suppress(asyncio.CancelledError):
            await ticker
    await browser_sessions.MANAGER.shutdown()
    await workspace_shutdown()
    await notion_shutdown()
    await github_shutdown()
    await local_chrome.shutdown()

app = FastAPI(title="Orbit API", version="0.2.0", lifespan=lifespan)
app.add_exception_handler(RequestValidationError, guards.validation_error)
app.add_exception_handler(RecursionError, guards.too_deep)
app.add_middleware(guards.JsonBodyGuard)
app.include_router(workspace_router)
app.include_router(notion_router)
app.include_router(github_router)
app.include_router(reminders_router)
app.include_router(browser_router)
app.include_router(workflows_router)
app.include_router(devices_router)
app.include_router(maps_router)
app.include_router(tasks_router)
app.include_router(device_commands_router)
app.include_router(conversations_router)
app.include_router(memory_router)
app.include_router(local_chrome.router)
# Local development can use web clients on localhost or the LAN.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization", "X-Orbit-Device"],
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
