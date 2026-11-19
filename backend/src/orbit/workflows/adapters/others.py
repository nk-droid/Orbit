import json
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5
from fastapi import HTTPException, Response
from orbit.accounts import Account
from orbit.browser.urls import origin
from ..config import WorkflowError
from ..templates import PLACEHOLDER, render_text, render_url
from .base import Adapter, OpSpec, StepResult


def _uuid(ctx, suffix=""):
    return str(uuid5(NAMESPACE_URL, f"orbit-workflow:{ctx.run_id}:{ctx.path}:{ctx.attempt}{suffix}"))


class RemindersAdapter(Adapter):
    capability = "reminders"
    ops = {
        "create": OpSpec("backend", "write", {"title": {"type": "text", "required": True}, "delayMinutes": {"type": "number"}}),
        "complete": OpSpec("backend", "write", {"title": {"type": "text", "required": True}}),
        "list": OpSpec("backend", "read", {}, model_insertable=True),
    }

    def from_events(self, events):
        steps = []
        for event in events:
            if event["op"] == "create":
                steps.append({"kind": "step", "capability": "reminders", "op": "create", "args": {"title": event["args"]["title"], "delayMinutes": max(1, int(event["args"].get("delayMinutes") or 60))}, "_event": event})
            elif event["op"] == "complete":
                steps.append({"kind": "step", "capability": "reminders", "op": "complete", "args": {"title": event["args"]["title"]}, "_event": event})
        return steps

    async def execute(self, ctx, step):
        from orbit import reminders
        owner = Account(uid=ctx.uid, email="workflow@orbit.invalid", emailVerified=True)
        args = step["args"]
        if step["op"] == "list":
            with reminders.database() as db:
                rows = db.execute("SELECT title, due_at FROM reminders WHERE uid=? AND status='pending' ORDER BY due_at LIMIT 25", (ctx.uid,)).fetchall()
            return StepResult("done", output=[{"title": r["title"], "due": r["due_at"]} for r in rows])
        title = render_text(args["title"], ctx.template)[:200]
        if step["op"] == "create":
            if ctx.checkpoint_data.get("dueAt"):
                due = datetime.fromisoformat(ctx.checkpoint_data["dueAt"])
            else:
                delay = float(render_text(str(args.get("delayMinutes", 60)), ctx.template))
                due = (datetime.now(timezone.utc) + timedelta(minutes=max(1.0, min(delay, 525600)))).replace(microsecond=0)
                ctx.remember(dueAt=due.isoformat())
            operation = reminders.ReminderOperation(operationId=_uuid(ctx), id=_uuid(ctx, ":id"), action="create", expectedRevision=0,
                                                    title=title, dueAt=due, timezone=ctx.timezone)
        else:
            target = ctx.checkpoint_data.get("target")
            if not target:
                with reminders.database() as db:
                    row = db.execute("SELECT id, revision FROM reminders WHERE uid=? AND status='pending' AND title=? ORDER BY due_at LIMIT 1", (ctx.uid, title)).fetchone()
                if row is None:
                    return StepResult("failed", error=f"No pending reminder called “{title}”.", code="not_found")
                target = {"id": row["id"], "revision": row["revision"]}
                ctx.remember(target=target)
            operation = reminders.ReminderOperation(operationId=_uuid(ctx), id=target["id"], action="complete", expectedRevision=target["revision"])
        try:
            result = reminders.apply_operation(operation, owner, Response())
        except HTTPException as error:
            detail = error.detail if isinstance(error.detail, dict) else {"message": error.detail}
            return StepResult("failed", error=detail.get("message"), code="reminder_conflict")
        return StepResult("done", output={"reminderId": result["reminder"]["id"], "title": result["reminder"]["title"]})


class CardsAdapter(Adapter):
    capability = "cards"
    ops = {
        "note": OpSpec("backend", "local", {"title": {"type": "text", "required": True}, "body": {"type": "text", "required": True}}, model_insertable=True),
        "checklist": OpSpec("backend", "local", {"title": {"type": "text", "required": True}, "body": {"type": "text"}, "items": {"type": "list"}, "from": {"type": "text"}, "label": {"type": "text"}}, model_insertable=True),
        "chart": OpSpec("backend", "local", {"title": {"type": "text", "required": True}, "from": {"type": "text", "required": True}, "label": {"type": "text", "required": True},
                                             "value": {"type": "text", "required": True}, "type": {"type": "text"}, "unit": {"type": "text"}}, model_insertable=True),
    }

    def from_events(self, events):
        steps = []
        for event in events:
            args = event["args"]
            if event["op"] in ("note", "checklist"):
                step_args = {"title": args.get("title", "")[:120], "body": args.get("body", "")[:1200]}
                if event["op"] == "checklist":
                    step_args["items"] = [str(i)[:200] for i in (args.get("items") or [])][:12]
                steps.append({"kind": "step", "capability": "cards", "op": event["op"], "args": step_args, "_event": event})
        return steps

    async def execute(self, ctx, step):
        args = step["args"]
        title = render_text(args["title"], ctx.template)[:120]
        if step["op"] == "note":
            return StepResult("done", output={"card": {"kind": "note", "title": title, "body": render_text(args["body"], ctx.template)[:1200]}})
        if step["op"] == "checklist":
            if args.get("from"):
                rows = ctx.outputs.get(args["from"]) or []
                items = [str(r.get(args.get("label", "title"), ""))[:200] if isinstance(r, dict) else str(r)[:200] for r in rows][:12]
            else:
                items = [render_text(i, ctx.template)[:200] for i in args.get("items", [])][:12]
            items = [i for i in items if i] or ["(nothing to list)"]
            return StepResult("done", output={"card": {"kind": "checklist", "title": title, "body": render_text(args.get("body", "") or title, ctx.template)[:1200], "items": items}})
        rows = [r for r in (ctx.outputs.get(args["from"]) or []) if isinstance(r, dict)][:12]
        labels, values = [], []
        for row in rows:
            try:
                values.append(float(str(row.get(args["value"])).replace(",", "")))
                labels.append(str(row.get(args["label"], ""))[:80] or f"#{len(labels) + 1}")
            except ValueError:
                continue
        if not labels:
            return StepResult("failed", error="There was nothing to chart.", code="empty")
        chart = {"type": args.get("type", "bar"), "dataKind": "sourced", "labels": labels, "series": [{"name": args["value"], "values": values}],
                 "source": "Orbit workflow", **({"unit": args["unit"]} if args.get("unit") else {})}
        return StepResult("done", output={"card": {"kind": "chart", "title": title, "body": f"{len(labels)} values from {args['from']}", "chart": chart}})


class DeviceAdapter(Adapter):
    capability = "device"
    ops = {"open_chrome": OpSpec("device", "local", {"action": {"type": "text", "required": True}, "mode": {"type": "text"}, "url": {"type": "url"}, "query": {"type": "text"}, "profile": {"type": "text"}})}

    def from_events(self, events):
        return [{"kind": "step", "capability": "device", "op": "open_chrome", "args": {k: v for k, v in event["args"].items() if k in ("action", "mode", "url", "query", "profile")}, "_event": event}
                for event in events if event["op"] == "open_chrome"]

    def sites(self, step):
        url = step.get("args", {}).get("url")
        if isinstance(url, str) and not url.startswith("{{"):
            value = origin(PLACEHOLDER.sub("x", url))
            return {value} if value else set()
        return set()

    async def execute(self, ctx, step):
        args = dict(step["args"])
        if args.get("url"):
            args["url"] = render_url(args["url"], ctx.template, ctx.sites)
        if args.get("query"):
            args["query"] = render_text(args["query"], ctx.template)[:512]
        return StepResult("waiting_device", data={"request": {"tool": "open_chrome", "args": args}})


class GoogleAdapter(Adapter):
    capability = "google"
    ops = {"call": OpSpec("backend", "consequential", {"service": {"type": "text", "required": True}, "connectionId": {"type": "text", "required": True},
                                                       "toolName": {"type": "text", "required": True}, "arguments": {"type": "json"}})}

    def available(self, uid):
        from orbit.workspace.config import ready
        return ready()

    def classify(self, step):
        from orbit.workspace.config import SERVICES
        names = SERVICES.get(step["args"].get("service"), {}).get("readTools", [])
        return "read" if step["args"].get("toolName") in names and not step.get("consequential") else "consequential"

    def connections(self, step):
        return {step["args"]["connectionId"]} if step.get("args", {}).get("connectionId") else set()

    def from_events(self, events):
        from orbit.workspace.config import unseal
        steps = []
        for event in events:
            if event["op"] == "call":
                arguments = unseal(event["args"]["sealedArguments"]) if event["args"].get("sealedArguments") else {}
                steps.append({"kind": "step", "capability": "google", "op": "call", "args": {"service": event["args"]["service"], "connectionId": event["args"]["connectionId"],
                              "toolName": event["args"]["toolName"], "arguments": arguments}, "_event": event})
        return steps

    async def execute(self, ctx, step):
        if not self.available(ctx.uid):
            return StepResult("failed", error="Google isn't set up on this Orbit server.", code="not_configured")
        from orbit.workspace import gateway as workspace
        from orbit.workspace.api import ToolRequest
        from orbit.workspace.config import WorkspaceError
        args = step["args"]
        arguments = json.loads(render_text(json.dumps(args.get("arguments") or {}), ctx.template))
        try:
            result = await workspace.invoke(ctx.uid, ToolRequest(operation="call", service=args["service"], connectionId=args["connectionId"], toolName=args["toolName"],
                                                                 arguments=arguments, operationId=_uuid(ctx)))
        except WorkspaceError as error:
            return StepResult("failed", error=error.detail["message"], code=error.detail["code"])
        return self._from_action(result["action"])

    @staticmethod
    def _from_action(action):
        status = action["status"]
        if status in ("pending", "executing", "confirmation_required"):
            return StepResult("waiting_approval", data={"workspaceAction": action["id"]})
        if status == "succeeded":
            return StepResult("done", output={"result": action.get("result")}, data={"workspaceAction": action["id"]})
        if status == "unknown":
            return StepResult("unknown", error="Google didn't confirm the outcome. Check before running it again.")
        if status in ("cancelled", "expired"):
            return StepResult("rejected", error="The Google change wasn't approved.")
        return StepResult("failed", error=(action.get("result") or {}).get("message") or "The Google step failed.")

    async def reconcile(self, ctx, step, checkpoint):
        from orbit.workspace import gateway as workspace
        from orbit.workspace.config import WorkspaceError
        try:
            action = workspace.reconcile(workspace.action(ctx.uid, checkpoint["data"]["workspaceAction"]))
        except WorkspaceError:
            return StepResult("failed", error="The Google task is no longer available.")
        result = self._from_action(action)
        return None if result.status == "waiting_approval" else result
