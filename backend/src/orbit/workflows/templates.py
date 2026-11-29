"""Placeholder templates for workflow arguments. No expressions, filters or code."""
import re
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo
from orbit.browser.urls import origin, validate_navigation
from .config import WorkflowError

PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)(?:\.([a-zA-Z_][a-zA-Z0-9_]*))?\s*\}\}")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def names(template):
    """Every (root, field) referenced by a template, recursively through lists and objects."""
    if isinstance(template, str):
        return [(m.group(1), m.group(2)) for m in PLACEHOLDER.finditer(template)]
    if isinstance(template, dict):
        return [n for v in template.values() for n in names(v)]
    if isinstance(template, list):
        return [n for v in template for n in names(v)]
    return []


class Context:
    """Values a template can use. Private parameters are substituted only when unmasked."""

    def __init__(self, params, private, private_labels, vars_, outputs, timezone="UTC", masked=False):
        self.params, self.private, self.private_labels = params, private, private_labels
        self.vars, self.outputs, self.timezone, self.masked = vars_, outputs, timezone, masked
        self.used_private = False

    def lookup(self, root, field):
        now = datetime.now(ZoneInfo(self.timezone))
        if root == "run":
            value = {"date": now.date().isoformat(), "weekday": now.strftime("%A"), "time": now.strftime("%H:%M")}.get(field)
        elif root in self.vars:
            value = self.vars[root]
            if field is not None:
                value = value.get(field) if isinstance(value, dict) else None
        elif root in self.private_labels and field is None:
            self.used_private = True
            value = f"«private: {self.private_labels[root]}»" if self.masked else self.private.get(root)
        elif root in self.params and field is None:
            value = self.params[root]
        elif root in self.outputs and field is None:
            value = self.outputs[root]
            if isinstance(value, list):
                value = ", ".join(str(item.get("title") or item.get("name") or next(iter(item.values()), "")) if isinstance(item, dict) else str(item) for item in value)
        else:
            value = None
        if value is None:
            raise WorkflowError("missing_value", f"The workflow has no value for {{{{{root}{'.' + field if field else ''}}}}}.", 409)
        return str(value)


def uses_private(template, ctx):
    return any(root in ctx.private_labels for root, _ in names(template))


def render_text(template, ctx):
    value = PLACEHOLDER.sub(lambda m: ctx.lookup(m.group(1), m.group(2)), template)
    return CONTROL.sub("", value)


def render_args(args, ctx):
    if isinstance(args, str):
        return render_text(args, ctx)
    if isinstance(args, dict):
        return {k: render_args(v, ctx) for k, v in args.items()}
    if isinstance(args, list):
        return [render_args(v, ctx) for v in args]
    return args


def render_url(template, ctx, sites):
    """Fixed host: only a placeholder at the very start may supply a whole site origin; every other value is percent-encoded."""
    if not isinstance(template, str):
        raise WorkflowError("invalid_template", "A URL template must be text.")
    leading = PLACEHOLDER.match(template)
    prefix, rest = "", template
    if leading and leading.start() == 0:
        value = ctx.lookup(leading.group(1), leading.group(2))
        if origin(value) not in sites:
            raise WorkflowError("outside_workflow_scope", "That site isn't part of this workflow.", 409)
        rest = template[leading.end():]
        prefix = value.rstrip("/") if rest.startswith("/") else value
    url = prefix + PLACEHOLDER.sub(lambda m: quote(ctx.lookup(m.group(1), m.group(2)), safe=""), rest)
    if CONTROL.search(url):
        raise WorkflowError("invalid_template", "The URL contains control characters.")
    url = validate_navigation(url)
    if origin(url) not in sites:
        raise WorkflowError("outside_workflow_scope", "That site isn't part of this workflow.", 409)
    return url
