"""Request hardening shared by every route: a JSON body check and a validation-error handler that never echoes input.
A JSON body is refused with 422 before any route sees it when it nests deeper than MAX_DEPTH, holds NaN or Infinity, or has a
string (value or key) that can't be encoded as UTF-8, which is what a lone surrogate such as "\\ud800" is. Without this,
those values reach SQLite, json.dumps or the response encoder and end as a 500."""
import json
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
MAX_DEPTH = 100
MAX_BODY = 32 * 1024 * 1024
class BadJson(ValueError):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
def _constant(name): raise BadJson("json_invalid", f"{name} isn't allowed in JSON.")
def check_text(value, what="text"):
    """Raise BadJson for a string that has no UTF-8 form (a lone surrogate)."""
    try: value.encode("utf-8")
    except UnicodeEncodeError: raise BadJson("invalid_text", f"A {what} contains a character that can't be stored (an unpaired surrogate).") from None
    return value
def check_json(raw: bytes):
    """Parse a JSON body and walk it without recursion. Returns the parsed value; raises BadJson."""
    try: value = json.loads(raw, parse_constant=_constant)
    except BadJson: raise
    except RecursionError: raise BadJson("too_deep", f"The JSON body nests deeper than {MAX_DEPTH} levels.") from None
    except ValueError: return None  # not valid JSON: the route's own parsing answers with its usual error
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, str): check_text(item)
        elif isinstance(item, float):
            if item != item or item in (float("inf"), float("-inf")): raise BadJson("json_invalid", "Numbers must be finite.")
        elif isinstance(item, (dict, list)):
            if depth > MAX_DEPTH: raise BadJson("too_deep", f"The JSON body nests deeper than {MAX_DEPTH} levels.")
            if isinstance(item, dict):
                for key, child in item.items(): check_text(key, "field name"); stack.append((child, depth + 1))
            else: stack.extend((child, depth + 1) for child in item)
    return value
def _problem(status, kind, message):
    return JSONResponse({"detail": [{"loc": ["body"], "msg": message, "type": kind}]}, status_code=status)
class JsonBodyGuard:
    """Pure ASGI middleware: buffers a JSON request body, checks it, then replays it to the app."""
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"): return await self.app(scope, receive, send)
        headers = {key.lower(): value for key, value in scope["headers"]}
        if b"json" not in headers.get(b"content-type", b""): return await self.app(scope, receive, send)
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect": return
            chunks.append(message.get("body", b"")); size += len(chunks[-1])
            if size > MAX_BODY: return await _problem(413, "too_large", "The request body is too large.")(scope, receive, send)
            if not message.get("more_body"): break
        body = b"".join(chunks)
        try: check_json(body)
        except BadJson as error: return await _problem(422, error.kind, str(error))(scope, receive, send)
        sent = False
        async def replay():
            nonlocal sent
            if not sent: sent = True; return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        await self.app(scope, replay, send)
def _safe(value, limit=200):
    if isinstance(value, int) and not isinstance(value, bool): return value
    return str(value).encode("utf-8", "replace").decode("utf-8")[:limit]
async def validation_error(request: Request, error: RequestValidationError):
    """FastAPI's default handler echoes each error's `input` and `ctx` (the caller's own data, possibly huge, deeply nested or
    not encodable). Keep where, what and which kind only."""
    return JSONResponse({"detail": [{"loc": [_safe(part) for part in item.get("loc", ())], "msg": _safe(item.get("msg", ""), 500), "type": _safe(item.get("type", ""))}
                                    for item in error.errors()]}, status_code=422)
async def too_deep(request: Request, error: RecursionError):
    return _problem(422, "too_deep", "The request nests too deeply to process.")
