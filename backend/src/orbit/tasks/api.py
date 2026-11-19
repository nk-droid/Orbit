"""Task routes. Every route needs a verified account and a registered device (design §7)."""
from datetime import timedelta
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query, Response
from orbit.accounts import Account, current_account
from orbit.devices import CurrentDevice, problem
from orbit.tasks import engine, store

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
Owner = Annotated[Account, Depends(current_account)]

def private(response: Response): response.headers["Cache-Control"] = "no-store"

@router.post("/commands")
def command(body: engine.Command, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    try:
        return engine.apply_command(owner.uid, device, body)
    except engine.Rejection as rejection:
        raise rejection.http() from rejection

@router.get("")
def list_tasks(owner: Owner, device: CurrentDevice, response: Response, state: Literal["active", "recent"] = "active", after: str = "", limit: Annotated[int, Query(ge=1, le=100)] = 50):
    private(response)
    engine.housekeeping(owner.uid)
    retention = store.CONFIG["retention"]
    with store.database() as db:
        terminal = "('completed','cancelled','expired')"
        if state == "active":
            window = store.stamp(store.clock() - timedelta(days=retention["activeDays"]))
            where, params = f"(status NOT IN {terminal} OR updated_at>=?)", [window]
        else:
            window = store.stamp(store.clock() - timedelta(days=retention["keepDays"]))
            where, params = f"status IN {terminal} AND updated_at>=?", [window]
        if after:
            where += " AND updated_at>?"
            params.append(after)
        rows = db.execute(f"SELECT id FROM tasks WHERE uid=? AND {where} ORDER BY updated_at DESC, id LIMIT ?", (owner.uid, *params, limit)).fetchall()
        return {"items": [store.checkpoint(db, owner.uid, store.load(db, owner.uid, row["id"]), device.id) for row in rows], "serverTime": store.stamp()}

@router.get("/{task_id}")
def get_task(task_id: str, owner: Owner, device: CurrentDevice, response: Response):
    private(response)
    engine.housekeeping(owner.uid)
    with store.database() as db:
        task = store.load(db, owner.uid, task_id)
        if task is None:
            raise problem(404, "not_found", "That task was not found.")
        return {"task": store.checkpoint(db, owner.uid, task, device.id)}

@router.get("/{task_id}/events")
def task_events(task_id: str, owner: Owner, device: CurrentDevice, response: Response, after: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=200)] = 200):
    private(response)
    with store.database() as db:
        if store.load(db, owner.uid, task_id) is None:
            raise problem(404, "not_found", "That task was not found.")
        rows = store.events_after(db, owner.uid, task_id, after, limit + 1)
        return {"items": [store.event_view(db, owner.uid, row, device.id) for row in rows[:limit]], "hasMore": len(rows) > limit}
