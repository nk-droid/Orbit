"""Hand-off point for user activity that saved workflows can learn from.

Capabilities report completed operations here without importing the workflow
engine. Operations performed by a workflow run are not reported, so replaying a
workflow never looks like new user activity.
"""
from contextvars import ContextVar

in_workflow: ContextVar[str | None] = ContextVar("orbit_in_workflow", default=None)
HOOKS: dict = {"record": None}


def record(uid, capability, op, args, effect, outcome="ok", source_record=None):
    hook = HOOKS["record"]
    if hook is None or in_workflow.get() is not None:
        return
    try:
        hook(uid, capability, op, args, effect, outcome, source_record)
    except Exception:
        pass  # learning from activity must never break the capability itself
