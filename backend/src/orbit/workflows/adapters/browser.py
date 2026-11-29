import re
from urllib.parse import parse_qsl, urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5
from orbit.browser import gateway, store as browser_store
from orbit.browser.config import BrowserError
from orbit.browser.sessions import MANAGER
from orbit.browser.urls import origin
from ..config import CONSEQUENTIAL, PERSONAL, WorkflowError
from ..match import find, matcher_from_line, parse_line
from ..templates import PLACEHOLDER, names, render_text, render_url, uses_private
from .base import Adapter, OpSpec, StepResult

_BLOCK = re.compile(r"captcha|verify you are (a )?human|are you a robot|sign in to continue|log in to continue|please sign in|access denied", re.I)


def _op_id(ctx, suffix=""):
    return str(uuid5(NAMESPACE_URL, f"orbit-workflow:{ctx.run_id}:{ctx.path}:{ctx.attempt}{suffix}"))


class BrowserAdapter(Adapter):
    capability = "browser"
    ops = {
        "open": OpSpec("backend", "read", {"url": {"type": "url", "required": True}}, reentry=True, model_insertable=True),
        "find": OpSpec("backend", "read", {"text": {"type": "text", "required": True}}, model_insertable=True),
        "act": OpSpec("backend", "write", {"action": {"type": "text", "required": True}, "target": {"type": "matcher"},
                                           "values": {"type": "list"}, "key": {"type": "text"}}),
        "fill": OpSpec("backend", "write", {"fields": {"type": "fields", "required": True}}),
        "attach": OpSpec("backend", "consequential", {"target": {"type": "matcher", "required": True}, "document": {"type": "document", "required": True}},
                         model_insertable=True),
    }

    def classify(self, step):
        if step.get("consequential") or step["op"] == "attach":
            return "consequential"
        if step["op"] == "fill" and any(f.get("submit") for f in step["args"].get("fields", [])):
            return "consequential"
        return self.ops[step["op"]].effect

    def sites(self, step):
        url = step.get("args", {}).get("url")
        if step["op"] == "open" and isinstance(url, str) and not url.startswith("{{"):
            value = origin(PLACEHOLDER.sub("x", url))
            return {value} if value else set()
        return set()

    def validate(self, step, definition):
        errors = super().validate(step, definition)
        args = step.get("args", {})
        if step["op"] == "act":
            if args.get("action") not in ("click", "select", "press"):
                errors.append(f"Step {step['id']}: action must be click, select or press.")
            if args.get("action") in ("click", "select") and not isinstance(args.get("target"), dict):
                errors.append(f"Step {step['id']} needs a target.")
        if step["op"] == "fill":
            fields = args.get("fields")
            if not isinstance(fields, list) or not 1 <= len(fields) <= 20 or not all(isinstance(f, dict) and isinstance(f.get("target"), dict) and isinstance(f.get("value"), str) for f in fields):
                errors.append(f"Step {step['id']}: fields must list 1–20 targets with values.")
        for key in ("target",):
            if key in args and not (isinstance(args[key], dict) and isinstance(args[key].get("role"), str) and isinstance(args[key].get("name"), str)):
                errors.append(f"Step {step['id']}: a target needs a role and a name.")
        if step["op"] == "open":
            url = args.get("url", "")
            if isinstance(url, str) and PLACEHOLDER.match(url) is None and not url.startswith(("http://", "https://")):
                errors.append(f"Step {step['id']}: the URL must start with http(s):// or a site placeholder.")
        return errors

    # ----- recording -----
    def from_events(self, events):
        steps, last_path = [], None
        for index, event in enumerate(events):
            args = event["args"]
            if event["op"] == "navigate":
                steps.append({"kind": "step", "capability": "browser", "op": "open", "args": {"url": args["url"]}, "_event": event})
            elif event["op"] == "find":
                steps.append({"kind": "step", "capability": "browser", "op": "find", "args": {"text": args["text"]}, "_event": event})
            elif event["op"] == "type":
                field = {"target": matcher_from_line(args.get("elementLine")), "value": event.get("literal", ""), "submit": bool(args.get("submit")),
                         "_personal": bool(PERSONAL.search(parse_line(args.get("elementLine"))[1] or "")), "_label": parse_line(args.get("elementLine"))[1]}
                if steps and steps[-1]["op"] == "fill" and steps[-1]["_url"] == args.get("url") and not steps[-1]["args"]["fields"][-1].get("submit"):
                    steps[-1]["args"]["fields"].append(field)
                else:
                    steps.append({"kind": "step", "capability": "browser", "op": "fill", "args": {"fields": [field]}, "_url": args.get("url"), "_event": event})
            elif event["op"] in ("click", "select", "press"):
                step_args = {"action": event["op"]}
                if event["op"] != "press":
                    step_args["target"] = matcher_from_line(args.get("elementLine"))
                if event["op"] == "select":
                    step_args["values"] = args.get("values") or []
                if event["op"] == "press":
                    step_args["key"] = args.get("key")
                name = parse_line(args.get("elementLine"))[1]
                following = next((e for e in events[index + 1:] if e["capability"] == "browser" and e["op"] == "navigate"), None)
                new_page = following is not None and urlsplit(following["args"]["url"]).path != urlsplit(args.get("url") or "").path
                consequential = bool(CONSEQUENTIAL.search(name or "")) or (event["op"] == "click" and new_page and steps and steps[-1]["op"] in ("fill",))
                steps.append({"kind": "step", "capability": "browser", "op": "act", "args": step_args, "consequential": consequential, "_event": event})
        for step in steps:
            step.pop("_url", None)
        return steps

    @staticmethod
    def candidate_parameters(step):
        """Literal values a draft may turn into parameters: query values and typed text."""
        found = []
        if step["op"] == "open":
            for key, value in parse_qsl(urlsplit(step["args"]["url"]).query):
                if value and len(value) <= 200 and "{{" not in value:
                    found.append({"arg": "url", "literal": value, "name": key, "private": False, "label": key})
        if step["op"] == "fill":
            for index, field in enumerate(step["args"]["fields"]):
                if field["value"] and "{{" not in field["value"]:
                    found.append({"arg": f"fields.{index}.value", "literal": field["value"], "name": field.get("_label") or f"field_{index + 1}",
                                  "private": field.get("_personal", False), "label": field.get("_label") or f"Field {index + 1}"})
        return found

    # ----- replay -----
    async def _ensure_page(self, ctx):
        session = MANAGER.get(ctx.uid)
        if not session:
            await gateway.tool(ctx.uid, {"operation": "start", "operationId": _op_id(ctx, ":start"), "_workflow": True})
            session = MANAGER.get(ctx.uid)
        target = ctx.state.get("lastOpen", {}).get(ctx.scope_key) or ctx.state.get("lastOpen", {}).get("")
        if target and session and session.url != target and not ctx.checkpoint_data.get("actions"):
            # Reads are safe to repeat, so each re-entry gets a fresh request ID (no cached replay).
            await gateway.tool(ctx.uid, {"operation": "navigate", "url": target, "operationId": str(uuid4()), "_workflow": True})
        ctx.apply_run_grants()
        return MANAGER.get(ctx.uid)

    async def _snapshot(self, ctx):
        result = await gateway.tool(ctx.uid, {"operation": "snapshot", "operationId": str(uuid4()), "_workflow": True})
        return result, MANAGER.get(ctx.uid)

    @staticmethod
    def _remember_page(ctx, result):
        """After a step succeeds, its page is where later steps in the same scope resume."""
        session = MANAGER.get(ctx.uid)
        if result is not None and result.status == "done" and session and session.url:
            ctx.state.setdefault("lastOpen", {})[ctx.scope_key] = session.url
        return result

    async def execute(self, ctx, step):
        return self._remember_page(ctx, await self._execute(ctx, step))

    async def _execute(self, ctx, step):
        args = step["args"]
        try:
            if step["op"] == "open":
                url = render_url(args["url"], ctx.template, ctx.sites)
                if not MANAGER.get(ctx.uid):
                    await gateway.tool(ctx.uid, {"operation": "start", "operationId": _op_id(ctx, ":start"), "_workflow": True})
                ctx.apply_run_grants()
                result = await gateway.tool(ctx.uid, {"operation": "navigate", "url": url, "operationId": _op_id(ctx), "_workflow": True})
                if result.get("status") != "ok":
                    return StepResult("failed", error=result.get("message") or "The page couldn't be opened.", code="blocked_by_site" if result.get("status") in ("url_blocked", "content_blocked") else result.get("status"))
                if _BLOCK.search(result.get("snapshot", "")[:6000]):
                    return StepResult("failed", error="The site asked for sign-in or a human check. Open it in your own browser.", code="blocked_by_site")
                ctx.state.setdefault("lastOpen", {})[ctx.scope_key] = MANAGER.get(ctx.uid).url
                return StepResult("done", output={"url": result.get("url"), "title": result.get("title")})
            session = await self._ensure_page(ctx)
            if step["op"] == "find":
                text = render_text(args["text"], ctx.template)
                result = await gateway.tool(ctx.uid, {"operation": "find", "text": text, "operationId": _op_id(ctx), "_workflow": True})
                matches = result.get("matches") or ""
                if result.get("status") != "ok" or not matches.strip() or matches.strip().lower() == "no matches":
                    return StepResult("failed", error=f"“{text}” wasn't found on the page.", code="not_found")
                return StepResult("done", output={"matches": matches[:2000]})
            page, session = await self._snapshot(ctx)
            if page.get("status") not in ("ok", "content_blocked"):
                return StepResult("failed", error=page.get("message") or "The page isn't available.", code=page.get("status"))
            if step["op"] == "act":
                return await self._act(ctx, step, session)
            if step["op"] == "fill":
                return await self._fill(ctx, step, session)
            if step["op"] == "attach":
                return await self._attach(ctx, step, session)
        except BrowserError as error:
            return StepResult("failed", error=error.detail["message"], code=error.detail["code"])
        raise WorkflowError("invalid_step", "Unsupported browser step.")

    def _target(self, ctx, step, session, matcher, index=None):
        guidance = ctx.guidance(index)
        if guidance:
            role = parse_line(session.refs.get(guidance, ""))[0]
            if role == matcher.get("role"):
                return guidance, None
        ref, count = find(session.snapshot, matcher)
        if ref:
            return ref, None
        return None, StepResult("waiting_user", data={"reason": "needs_guidance", "field": index, "role": matcher.get("role"), "name": matcher.get("name"), "candidates": count},
                                error=f"Couldn't find exactly one {matcher.get('role')} named “{matcher.get('name')}” ({count} found).")

    async def _act(self, ctx, step, session):
        args = step["args"]
        request = {"operation": args["action"], "operationId": _op_id(ctx), "_workflow": True, "_review": self.classify(step) == "consequential"}
        if args["action"] != "press":
            ref, waiting = self._target(ctx, step, session, args["target"])
            if waiting:
                return waiting
            request.update(ref=ref, element=args["target"].get("name"))
        if args["action"] == "select":
            request["values"] = [render_text(v, ctx.template) for v in args.get("values", [])]
            if uses_private(args.get("values", []), ctx.template):
                request["_private"] = True
        if args["action"] == "press":
            request["key"] = args.get("key")
        return self._from_browser(await gateway.tool(ctx.uid, request), {})

    async def _fill(self, ctx, step, session):
        fields = step["args"]["fields"]
        phase = ctx.checkpoint_data.get("phase", "fields")
        plain = [(i, f) for i, f in enumerate(fields) if not f.get("submit")]
        submit = [(i, f) for i, f in enumerate(fields) if f.get("submit")]
        group = plain if phase == "fields" and plain else submit
        if phase == "fields" and not plain:
            phase = "submit"
        actions = []
        for index, field in group:
            ref, waiting = self._target(ctx, step, session, field["target"], index)
            if waiting:
                for action in actions:
                    gateway.reject(ctx.uid, action)
                return waiting
            result = await gateway.tool(ctx.uid, {"operation": "type", "ref": ref, "element": field["target"].get("name"), "text": render_text(field["value"], ctx.template),
                                                   "submit": bool(field.get("submit")), "operationId": _op_id(ctx, f":{phase}:{index}"), "_workflow": True, "_review": True,
                                                   **({"_private": True} if uses_private(field["value"], ctx.template) else {})})
            if result.get("status") != "approval_required":
                for action in actions:
                    gateway.reject(ctx.uid, action)
                return self._from_browser(result, {})
            actions.append(result["action"]["id"])
        data = {"phase": phase, "actions": actions, "batch": None}
        if phase == "fields" and ctx.policy.get("batchFormReview") and len(actions) > 1:
            data["batch"] = gateway.create_batch(ctx.uid, actions)["id"]
        return StepResult("waiting_approval", data=data)

    async def _attach(self, ctx, step, session):
        document = ctx.document(render_text(step["args"]["document"], ctx.template))
        ref, waiting = self._target(ctx, step, session, step["args"]["target"])
        if waiting:
            return waiting
        result = await gateway.tool(ctx.uid, {"operation": "_attach", "ref": ref, "element": step["args"]["target"].get("name"), "path": document["path"],
                                               "fileName": document["name"], "operationId": _op_id(ctx), "_workflow": True})
        return self._from_browser(result, {})

    @staticmethod
    def _from_browser(result, data):
        action = result.get("action") or {}
        status = action.get("status") if action.get("status") else result.get("status")
        if status in ("approval_required", "pending_approval", "executing"):
            return StepResult("waiting_approval", data={**data, "actions": [action["id"]]})
        if status == "succeeded":
            return StepResult("done", output={"done": True}, data={**data, "actions": [action["id"]]} if action.get("id") else data)
        if status == "unknown":
            return StepResult("unknown", error=action.get("message") or "The browser didn't confirm this step.")
        if status in ("rejected", "expired"):
            return StepResult("rejected", error="You didn't approve this step.")
        if status == "sensitive_field":
            return StepResult("failed", error=result.get("message"), code="sensitive_field")
        return StepResult("failed", error=result.get("message") or (result.get("action") or {}).get("message") or "The browser step failed.", code=status)

    async def reconcile(self, ctx, step, checkpoint):
        return self._remember_page(ctx, await self._reconcile(ctx, step, checkpoint))

    async def _reconcile(self, ctx, step, checkpoint):
        data = checkpoint["data"]
        statuses = [(browser_store.get(ctx.uid, a) or {"status": "expired"})["status"] for a in data.get("actions", [])]
        if any(s in ("pending_approval", "executing") for s in statuses):
            return None
        if any(s == "unknown" for s in statuses):
            return StepResult("unknown", data=data, error="The browser didn't confirm this step. Check the page before running it again.")
        if any(s in ("rejected", "expired") for s in statuses):
            return StepResult("rejected", data=data, error="You didn't approve this step.")
        if any(s == "stale" for s in statuses):
            if data.get("retried"):
                return StepResult("failed", data=data, error="The page kept changing before the step could run.", code="stale")
            ctx.checkpoint_data.update(retried=True)
            ctx.attempt += 1
            return await self.execute(ctx, step)
        if any(s == "failed" for s in statuses):
            return StepResult("failed", data=data, error="A browser action failed.")
        if step["op"] == "fill" and data.get("phase") == "fields" and any(f.get("submit") for f in step["args"]["fields"]):
            ctx.checkpoint_data.update(phase="submit")
            session = await self._ensure_page(ctx)
            _, session = await self._snapshot(ctx)
            return await self._fill(ctx, step, session)
        return StepResult("done", data=data, output={"done": True})
