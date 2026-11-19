"""Active workflow scopes for browse_web, keyed by Orbit account.

While a workflow run waits for the assistant, the account's browser calls must
stay within the step's operations and sites. Links seen in served pages are
collected so the run can verify that URLs the assistant returns are real.
"""
import re
from urllib.parse import urljoin
from .urls import origin

ACTIVE: dict[str, dict] = {}
_LINK = re.compile(r"^\s*-\s*/url:\s*(\S+)\s*$", re.M)


def set_scope(uid, run_id, step, operations, sites):
    ACTIVE[uid] = {"runId": run_id, "step": step, "operations": set(operations), "sites": set(sites), "links": set(), "pages": set()}


def clear_scope(uid, run_id=None):
    if uid in ACTIVE and (run_id is None or ACTIVE[uid]["runId"] == run_id):
        ACTIVE.pop(uid, None)


def get(uid):
    return ACTIVE.get(uid)


def observe(uid, page_url, snapshot):
    scope = ACTIVE.get(uid)
    if not scope or not page_url:
        return
    scope["pages"].add(page_url)
    for raw in _LINK.findall(snapshot or "")[:2000]:
        absolute = urljoin(page_url, raw)
        if origin(absolute):
            scope["links"].add(absolute)


def allows_origin(scope, url):
    return origin(url) in scope["sites"]


# Private workflow values typed into pages are masked in everything the assistant can read.
PRIVATE: dict[str, dict[str, set]] = {}


def set_private(uid, run_id, values):
    secrets = {str(v) for v in values if isinstance(v, str) and len(v.strip()) >= 3}
    if secrets:
        PRIVATE.setdefault(uid, {})[run_id] = secrets
    else:
        clear_private(uid, run_id)


def clear_private(uid, run_id):
    runs = PRIVATE.get(uid)
    if runs is not None:
        runs.pop(run_id, None)
        if not runs:
            PRIVATE.pop(uid, None)


def redact(uid, text):
    if not isinstance(text, str) or uid not in PRIVATE:
        return text
    for secret in sorted({s for values in PRIVATE[uid].values() for s in values}, key=len, reverse=True):
        text = text.replace(secret, "«private»")
    return text
