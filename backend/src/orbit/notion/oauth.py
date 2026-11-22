"""Notion OAuth (spec §6.2–6.3): RFC 9728 + RFC 8414 discovery, one dynamic client registration per issuer,
authorization code with PKCE S256 and `resource`, and rotating refresh tokens handled so a rotated-away token is never sent.

Notion revokes the whole grant when an old refresh token is replayed, so:
- refreshes for one connection never overlap (an asyncio lock per connection, and the row is re-read inside it);
- the rotated token is written in the same compare-and-swap as the new access token;
- `invalid_grant` is terminal: the connection becomes reconnect_required and is never refreshed again.
The server runs one worker (scripts/run-backend.sh); several workers would need a cross-process lease around refresh.
"""
import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlencode, urlsplit
from uuid import uuid4
import httpx
from .config import POLICY, NotionError, cipher, endpoint, redirect_uri, resource, seal, unseal
from .store import connection, database, public_connection
from . import transport
HTTP_TRANSPORT = None  # tests install an httpx.MockTransport here
RETRY_DELAYS = (1.0, 3.0)  # a transient refresh failure is retried at most twice, well within 30 s
_locks = {}
_discovery = {}
def _client():
    return httpx.AsyncClient(timeout=20, follow_redirects=False, transport=HTTP_TRANSPORT)
def _origin(url):
    part = urlsplit(url)
    return f"{part.scheme}://{part.netloc}"
def _same_origin(url, origin, local_ok):
    part = urlsplit(url)
    secure = part.scheme == "https" or (local_ok and part.scheme == "http" and part.hostname in ("localhost", "127.0.0.1"))
    return secure and _origin(url) == origin and not part.username and not part.password
async def discover(fresh=False):
    """Protected-resource metadata, then authorization-server metadata, cached for 24 hours."""
    url = endpoint()
    hit = None if fresh else _discovery.get(url)
    if hit and time.time() - hit[0] < POLICY["discoveryTtlSeconds"]: return hit[1]
    local_ok = urlsplit(url).hostname in ("localhost", "127.0.0.1")
    try:
        async with _client() as client:
            probe = await client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"Accept": "application/json, text/event-stream"})
            header = probe.headers.get("www-authenticate", "")
            match = re.search(r'resource_metadata="([^"]+)"', header)
            if probe.status_code != 401 or not match: raise ValueError("No OAuth challenge")
            metadata_url = match.group(1)
            if not _same_origin(metadata_url, _origin(url), local_ok): raise ValueError("Resource metadata on another origin")
            protected = (await client.get(metadata_url)).raise_for_status().json()
            issuer = protected["authorization_servers"][0]
            if not isinstance(issuer, str) or _origin(issuer) != issuer.rstrip("/") or not _same_origin(issuer, _origin(issuer), local_ok): raise ValueError("Invalid issuer")
            issuer = issuer.rstrip("/")
            server = (await client.get(issuer + "/.well-known/oauth-authorization-server")).raise_for_status().json()
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise NotionError("mcp_unavailable", "Orbit couldn’t reach Notion’s sign-in service. Try again in a moment.", 503)
    if server.get("issuer", "").rstrip("/") != issuer: raise NotionError("oauth_unsupported", "Notion’s sign-in metadata didn’t match its issuer. Orbit won’t connect.", 502)
    if "S256" not in server.get("code_challenge_methods_supported", []): raise NotionError("oauth_unsupported", "Notion’s sign-in service doesn’t offer PKCE S256. Orbit won’t connect.", 502)
    for key in ("authorization_endpoint", "token_endpoint"):
        if not isinstance(server.get(key), str) or not _same_origin(server[key], issuer, local_ok): raise NotionError("oauth_unsupported", "Notion’s sign-in endpoints are not on its issuer. Orbit won’t connect.", 502)
    for key in ("registration_endpoint", "revocation_endpoint", "introspection_endpoint"):
        if key in server and not (isinstance(server[key], str) and _same_origin(server[key], issuer, local_ok)): server.pop(key)
    value = {"issuer": issuer, **{key: server[key] for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint", "revocation_endpoint", "introspection_endpoint") if key in server}}
    _discovery[url] = (time.time(), value)
    return value
async def client_for(meta):
    """The stored registration for this issuer and redirect URI, registering once if there is none (re-registering orphans grants)."""
    redirect = redirect_uri()
    with database() as db: row = db.execute("SELECT * FROM notion_clients WHERE issuer=?", (meta["issuer"],)).fetchone()
    if row and row["redirect_uri"] == redirect: return {"client_id": row["client_id"], **unseal(row["registration"])}
    if "registration_endpoint" not in meta: raise NotionError("oauth_unsupported", "Notion didn’t offer client registration, and no client is configured.", 502)
    body = {"client_name": "Orbit", "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "token_endpoint_auth_method": "none"}
    try:
        async with _client() as client:
            response = await client.post(meta["registration_endpoint"], json=body)
            response.raise_for_status(); registration = response.json()
        if not isinstance(registration.get("client_id"), str) or not registration["client_id"]: raise ValueError("Missing client ID")
    except (httpx.HTTPError, ValueError, TypeError):
        raise NotionError("registration_failed", "Notion didn’t accept Orbit’s app registration. Try again later.", 502)
    stored = {key: registration[key] for key in ("client_secret", "token_endpoint_auth_method") if isinstance(registration.get(key), str)}
    with database() as db:
        db.execute("INSERT INTO notion_clients VALUES (?,?,?,?,?) ON CONFLICT(issuer) DO UPDATE SET client_id=excluded.client_id,registration=excluded.registration,redirect_uri=excluded.redirect_uri,registered_at=excluded.registered_at",
                   (meta["issuer"], registration["client_id"], seal(stored), redirect, time.time()))
    return {"client_id": registration["client_id"], **stored}
def _client_auth(registration):
    data = {"client_id": registration["client_id"]}
    if registration.get("client_secret") and registration.get("token_endpoint_auth_method") != "none": data["client_secret"] = registration["client_secret"]
    return data
def _registration(issuer, client_id):
    with database() as db: row = db.execute("SELECT * FROM notion_clients WHERE issuer=? AND client_id=?", (issuer, client_id)).fetchone()
    return {"client_id": client_id, **(unseal(row["registration"]) if row else {})}
async def start(uid, label="", read_only=False, expected=None):
    cipher()
    existing = connection(uid, expected, any_status=True) if expected else None
    meta = await discover()
    registration = await client_for(meta)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    payload = {"verifier": verifier, "issuer": meta["issuer"], "clientId": registration["client_id"], "label": label.strip()[:80], "readOnly": bool(read_only),
               "expected": {"workspaceId": existing["workspace_id"], "userId": existing["notion_user_id"]} if existing else None}
    with database() as db:
        if db.execute("SELECT COUNT(*) FROM notion_oauth_states WHERE uid=?", (uid,)).fetchone()[0] >= 10:
            raise NotionError("too_many_attempts", "Finish or wait for the existing Notion connection attempts before starting another.", 429)
        db.execute("INSERT INTO notion_oauth_states VALUES (?,?,?,?)", (hashlib.sha256(state.encode()).hexdigest(), uid, seal(payload), time.time() + 600))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"response_type": "code", "client_id": registration["client_id"], "redirect_uri": redirect_uri(), "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256", "resource": resource(), "scope": "default"}
    return {"authorizationUrl": meta["authorization_endpoint"] + "?" + urlencode(query), "expiresIn": 600}
def _declined(error, description):
    text = f"{error} {description or ''}".lower()
    if "guest" in text: return NotionError("guest_not_allowed", "Notion guests can’t connect apps. Ask to be made a member of this workspace.", 403)
    if re.search(r"admin|polic|block|not allowed|restricted", text): return NotionError("blocked_by_admin", "A workspace owner has blocked this app in Notion’s MCP settings.", 403)
    return NotionError("authorization_declined", "Notion connection was cancelled. Existing connections are unchanged.")
def _identity(result):
    """notion-get-self returns {workspace:{id,name}, user:{type,id,name}} as structured content or as JSON text."""
    data = result.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(result, "model_dump") else dict(result)
    values = [data.get("structuredContent")] + [part.get("text") for part in data.get("content", []) if part.get("type") == "text"]
    for value in values:
        if isinstance(value, str):
            try: value = json.loads(value)
            except ValueError: continue
        if isinstance(value, dict):
            value = value.get("self", value)
            if isinstance(value.get("workspace"), dict) and isinstance(value.get("user"), dict): return value
    return None
async def exchange_code(code, state, error=None, description=None, iss=None):
    digest = hashlib.sha256((state or "").encode()).hexdigest()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM notion_oauth_states WHERE digest=? AND expires_at>?", (digest, time.time())).fetchone()
        if row is None: db.execute("ROLLBACK"); raise NotionError("invalid_state", "This Notion connection link expired or was already used.")
        db.execute("DELETE FROM notion_oauth_states WHERE digest=?", (digest,)); db.execute("COMMIT")
    if error or not code: raise _declined(error or "", description)
    payload = unseal(row["payload"])
    if iss is not None and iss.rstrip("/") != payload["issuer"]: raise NotionError("invalid_issuer", "This Notion sign-in came from an unexpected issuer. Nothing was connected.")
    meta = await discover()
    if meta["issuer"] != payload["issuer"]: raise NotionError("invalid_issuer", "Notion’s sign-in service changed during connection. Try again.")
    registration = _registration(payload["issuer"], payload["clientId"])
    try:
        async with _client() as client:
            response = await client.post(meta["token_endpoint"], data={"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(), "code_verifier": payload["verifier"], "resource": resource(), **_client_auth(registration)})
            if response.status_code >= 400:
                body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
                raise _declined(body.get("error", ""), body.get("error_description")) if body.get("error") in ("access_denied", "unauthorized_client") else ValueError("token error")
            tokens = response.json()
        if not isinstance(tokens.get("access_token"), str) or not tokens["access_token"]: raise ValueError("Missing access token")
        if not isinstance(tokens.get("refresh_token"), str) or not tokens["refresh_token"]: raise ValueError("Missing refresh token")
        expires_in = int(tokens.get("expires_in", 3600))
        if not 60 <= expires_in <= 30 * 86400: raise ValueError("Invalid token lifetime")
    except NotionError: raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
        raise NotionError("authorization_failed", "Notion couldn’t complete this connection. Try connecting again.", 400)
    identity = None
    try: identity = _identity(await transport.call_with_token(tokens["access_token"], "notion-get-self", {}))
    except Exception: identity = None
    workspace_id = tokens.get("workspace_id") or (identity or {}).get("workspace", {}).get("id")
    user_id = tokens.get("user_id") or (identity or {}).get("user", {}).get("id")
    if not isinstance(workspace_id, str) or not workspace_id or not isinstance(user_id, str) or not user_id:
        raise NotionError("authorization_failed", "Notion didn’t say which workspace was connected. Try connecting again.", 400)
    expected = payload["expected"]
    if expected and (expected["workspaceId"] != workspace_id or expected["userId"] != user_id):
        raise NotionError("wrong_account", "Choose the same Notion workspace and user when reconnecting. Use Add workspace for another one.")
    workspace_name = str((identity or {}).get("workspace", {}).get("name") or "Notion workspace")[:120]
    user = (identity or {}).get("user", {})
    user_name, user_type = str(user.get("name") or "")[:120], str(user.get("type") or "person")[:20]
    now = time.time()
    sealed = seal({"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"], "expires_at": now + expires_in})
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM notion_connections WHERE uid=? AND workspace_id=? AND notion_user_id=?", (row["uid"], workspace_id, user_id)).fetchone()
        identifier = old["id"] if old else str(uuid4())
        label = payload["label"] or (old["label"] if old else workspace_name)
        read_only = int(payload["readOnly"] or (bool(old["read_only"]) if old and not payload["label"] else False))
        db.execute("""INSERT INTO notion_connections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,'connected',?,?)
            ON CONFLICT(uid,workspace_id,notion_user_id) DO UPDATE SET issuer=excluded.issuer,client_id=excluded.client_id,workspace_name=excluded.workspace_name,
            user_name=excluded.user_name,user_type=excluded.user_type,label=excluded.label,tokens=excluded.tokens,token_expires_at=excluded.token_expires_at,
            read_only=excluded.read_only,revision=notion_connections.revision+1,status='connected',updated_at=excluded.updated_at""",
                   (row["uid"], identifier, payload["issuer"], payload["clientId"], user_id, workspace_id, workspace_name, user_name, user_type, label, sealed, now + expires_in, read_only, now, now))
        db.execute("COMMIT")
    transport.invalidate(row["uid"], identifier)
    return public_connection(connection(row["uid"], identifier))
def mark_reconnect(uid, identifier):
    with database() as db:
        db.execute("UPDATE notion_connections SET status='reconnect_required',tokens=NULL,revision=revision+1,updated_at=? WHERE uid=? AND id=? AND status='connected'", (time.time(), uid, identifier))
    transport.invalidate(uid, identifier)
async def _refresh_request(meta, registration, refresh_token):
    """One token-endpoint call. Returns ('ok', body), ('terminal', None) for invalid_grant/invalid_client, or ('transient', None)."""
    try:
        async with _client() as client:
            response = await client.post(meta["token_endpoint"], data={"grant_type": "refresh_token", "refresh_token": refresh_token, "resource": resource(), **_client_auth(registration)})
        body = response.json() if response.content else {}
    except (httpx.HTTPError, ValueError): return "transient", None
    if response.status_code == 200 and isinstance(body.get("access_token"), str) and body["access_token"]: return "ok", body
    if response.status_code in (400, 401) and body.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"): return "terminal", None
    return "transient", None
async def access_token(uid, identifier, force=False):
    """A valid access token for the connection, refreshing it at most once at a time (spec §6.3, Requirement 2)."""
    def live():
        row = connection(uid, identifier, any_status=True)
        if row["status"] == "reconnect_required": raise NotionError("reconnect_required", "Reconnect this Notion workspace on the Notion workspaces card.", 401)
        if row["status"] != "connected": raise NotionError("connection_missing", "That Notion workspace is disconnected or unavailable.", 404)
        return row
    live()
    lock = _locks.setdefault((uid, identifier), asyncio.Lock())
    async with lock:
        row = live()  # re-read inside the lock: another request may already have refreshed
        sealed_before = row["tokens"]
        if not sealed_before: raise NotionError("reconnect_required", "Reconnect this Notion workspace on the Notion workspaces card.", 401)
        tokens = unseal(sealed_before)
        now = time.time()
        if not force and tokens["expires_at"] > now + POLICY["refreshMarginSeconds"]: return tokens["access_token"]
        meta = await discover()
        registration = _registration(row["issuer"], row["client_id"])
        outcome, body = "transient", None
        for delay in (0.0,) + RETRY_DELAYS:
            if delay: await asyncio.sleep(delay)
            outcome, body = await _refresh_request(meta, registration, tokens["refresh_token"])
            if outcome != "transient": break
        if outcome == "terminal":
            mark_reconnect(uid, identifier)
            raise NotionError("reconnect_required", "Notion ended this connection. Reconnect this Notion workspace on the Notion workspaces card.", 401)
        if outcome == "transient":
            if not force and tokens["expires_at"] > time.time() + 30: return tokens["access_token"]  # still valid: keep working, refresh again later
            raise NotionError("mcp_unavailable", "Notion’s sign-in service is unavailable right now. No result was confirmed.", 503)
        try: expires_in = max(60, min(int(body.get("expires_in", 3600)), 30 * 86400))
        except (TypeError, ValueError): expires_in = 3600
        rotated = body.get("refresh_token") if isinstance(body.get("refresh_token"), str) and body["refresh_token"] else tokens["refresh_token"]
        fresh = {"access_token": body["access_token"], "refresh_token": rotated, "expires_at": time.time() + expires_in}
        sealed = seal(fresh)
        # Compare-and-swap on the sealed token blob, not the revision: a refresh must not void pending reviews.
        with database() as db:
            changed = db.execute("UPDATE notion_connections SET tokens=?,token_expires_at=?,updated_at=? WHERE uid=? AND id=? AND tokens=? AND status='connected'",
                                 (sealed, fresh["expires_at"], time.time(), uid, identifier, sealed_before)).rowcount
            if not changed:
                # Another writer touched the row (for example a reconnect). Keep the newest tokens Notion gave us if the connection is still live.
                live = db.execute("SELECT status FROM notion_connections WHERE uid=? AND id=?", (uid, identifier)).fetchone()
                if not live or live["status"] != "connected": raise NotionError("connection_changed", "This Notion connection changed. Review the workspace and retry.", 409)
                db.execute("UPDATE notion_connections SET tokens=?,token_expires_at=?,updated_at=? WHERE uid=? AND id=? AND status='connected'", (sealed, fresh["expires_at"], time.time(), uid, identifier))
        return fresh["access_token"]
async def disconnect(uid, identifier):
    row = connection(uid, identifier, any_status=True)
    tokens = unseal(row["tokens"]) if row["tokens"] else None
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE notion_connections SET tokens=NULL,status='disconnected',revision=revision+1,updated_at=? WHERE uid=? AND id=?", (time.time(), uid, identifier))
        db.execute("UPDATE notion_actions SET status='cancelled',updated_at=? WHERE uid=? AND connection_id=? AND status='pending'", (time.time(), uid, identifier))
        db.execute("COMMIT")
    transport.invalidate(uid, identifier)
    revoked = False
    if tokens:
        try:
            meta = await discover()
            if "revocation_endpoint" in meta:
                async with _client() as client:
                    response = await client.post(meta["revocation_endpoint"], data={"token": tokens["refresh_token"], "token_type_hint": "refresh_token", **_client_auth(_registration(row["issuer"], row["client_id"]))})
                revoked = response.status_code < 400
        except (NotionError, httpx.HTTPError): revoked = False
    return {"status": "disconnected", "revoked": revoked,
            "message": "This Notion workspace is disconnected from Orbit." + ("" if revoked else " You can also remove Orbit in Notion under Settings → Connections.")}
async def check(uid, identifier):
    """Introspects the access token (RFC 7662). An inactive token makes the connection reconnect_required."""
    row = connection(uid, identifier, any_status=True)
    if row["status"] != "connected" or not row["tokens"]: return {"status": "reconnect_required", "active": False, "connection": public_connection(row)}
    meta = await discover()
    if "introspection_endpoint" not in meta: return {"status": "ok", "active": None, "connection": public_connection(row), "message": "Notion doesn’t offer a connection check."}
    token = await access_token(uid, identifier)
    try:
        async with _client() as client:
            response = await client.post(meta["introspection_endpoint"], data={"token": token, **_client_auth(_registration(row["issuer"], row["client_id"]))})
        active = response.status_code == 200 and response.json().get("active") is True
    except (httpx.HTTPError, ValueError):
        raise NotionError("mcp_unavailable", "Notion’s connection check is unavailable right now.", 503)
    if not active: mark_reconnect(uid, identifier)
    return {"status": "ok" if active else "reconnect_required", "active": active, "connection": public_connection(connection(uid, identifier, any_status=True))}
