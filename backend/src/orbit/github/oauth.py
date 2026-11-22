"""GitHub App user authorization (spec §6.2): state + PKCE, code exchange with the client secret, identity from GET /user,
8-hour access tokens refreshed 60 s before expiry under a per-connection lock, rotated refresh tokens stored in the same write.
GitHub reports token errors with HTTP 200 and an `error` field, so both shapes are handled."""
import asyncio
import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode
from uuid import uuid4
import httpx
from .config import POLICY, GitHubError, api_base, app, cipher, seal, unseal, web_base
from .store import connection, database, public_connection
HTTP_TRANSPORT = None  # tests install an httpx.MockTransport here
RETRY_DELAYS = (1.0, 3.0)
TERMINAL = ("bad_refresh_token", "incorrect_client_credentials", "invalid_grant", "unauthorized_client", "bad_verification_code")
_locks = {}
API_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Orbit"}
def client(**extra): return httpx.AsyncClient(timeout=20, follow_redirects=False, transport=HTTP_TRANSPORT, **extra)
def start(uid, label="", read_only=False, expected=None):
    cfg = app(); cipher()
    existing = connection(uid, expected, any_status=True) if expected else None
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    payload = {"verifier": verifier, "label": label.strip()[:80], "readOnly": bool(read_only), "expectedUser": existing["github_user_id"] if existing else None}
    with database() as db:
        if db.execute("SELECT COUNT(*) FROM github_oauth_states WHERE uid=?", (uid,)).fetchone()[0] >= 10:
            raise GitHubError("too_many_attempts", "Finish or wait for the existing GitHub connection attempts before starting another.", 429)
        db.execute("INSERT INTO github_oauth_states VALUES (?,?,?,?)", (hashlib.sha256(state.encode()).hexdigest(), uid, seal(payload), time.time() + 600))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "allow_signup": "false"}
    return {"authorizationUrl": f"{web_base()}/login/oauth/authorize?" + urlencode(query), "expiresIn": 600}
def _lifetime(body):
    """(expires_at, refresh_token) from a token response. Apps with token expiry off return neither, and never refresh."""
    expires = body.get("expires_in")
    if expires is None: return None
    value = int(expires)
    if not 60 <= value <= 30 * 86400: raise ValueError("Invalid token lifetime")
    return time.time() + value
async def exchange_code(code, state, error=None):
    digest = hashlib.sha256((state or "").encode()).hexdigest()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM github_oauth_states WHERE digest=? AND expires_at>?", (digest, time.time())).fetchone()
        if row is None: db.execute("ROLLBACK"); raise GitHubError("invalid_state", "This GitHub connection link expired or was already used.")
        db.execute("DELETE FROM github_oauth_states WHERE digest=?", (digest,)); db.execute("COMMIT")
    if error or not code: raise GitHubError("authorization_declined", "GitHub connection was cancelled. Existing connections are unchanged.")
    cfg, payload = app(), unseal(row["payload"])
    try:
        async with client() as http:
            response = await http.post(f"{web_base()}/login/oauth/access_token", headers={"Accept": "application/json"},
                                       data={"client_id": cfg["client_id"], "client_secret": cfg["client_secret"], "code": code, "redirect_uri": cfg["redirect_uri"], "code_verifier": payload["verifier"]})
            tokens = response.json()
            if response.status_code >= 400 or tokens.get("error") or not isinstance(tokens.get("access_token"), str) or not tokens["access_token"]: raise ValueError("token error")
            expires_at = _lifetime(tokens)
            user = await http.get(f"{api_base()}/user", headers={**API_HEADERS, "Authorization": f"Bearer {tokens['access_token']}"})
            user.raise_for_status(); identity = user.json()
        user_id, login = str(identity["id"]), str(identity["login"])
        if not user_id or not login: raise ValueError("Missing identity")
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
        raise GitHubError("authorization_failed", "GitHub couldn’t complete this connection. Try connecting again.", 400)
    if payload["expectedUser"] and payload["expectedUser"] != user_id:
        raise GitHubError("wrong_account", "Choose the same GitHub account when reconnecting. Use Add account for another one.")
    now = time.time()
    sealed = seal({"access_token": tokens["access_token"], "refresh_token": tokens.get("refresh_token"), "expires_at": expires_at})
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM github_connections WHERE uid=? AND github_user_id=?", (row["uid"], user_id)).fetchone()
        identifier = old["id"] if old else str(uuid4())
        label = payload["label"] or (old["label"] if old else login)
        read_only = int(payload["readOnly"] or (bool(old["read_only"]) if old and not payload["label"] else False))
        db.execute("""INSERT INTO github_connections VALUES (?,?,?,?,?,?,?,?,1,'connected',?,?)
            ON CONFLICT(uid,github_user_id) DO UPDATE SET login=excluded.login,label=excluded.label,tokens=excluded.tokens,token_expires_at=excluded.token_expires_at,
            read_only=excluded.read_only,revision=github_connections.revision+1,status='connected',updated_at=excluded.updated_at""",
                   (row["uid"], identifier, user_id, login, label, sealed, expires_at, read_only, now, now))
        db.execute("COMMIT")
    from . import transport
    transport.invalidate(row["uid"], identifier)
    return public_connection(connection(row["uid"], identifier))
def mark_reconnect(uid, identifier):
    with database() as db:
        db.execute("UPDATE github_connections SET status='reconnect_required',tokens=NULL,revision=revision+1,updated_at=? WHERE uid=? AND id=? AND status='connected'", (time.time(), uid, identifier))
    from . import transport
    transport.invalidate(uid, identifier)
async def _refresh_request(refresh_token):
    cfg = app()
    try:
        async with client() as http:
            response = await http.post(f"{web_base()}/login/oauth/access_token", headers={"Accept": "application/json"},
                                       data={"client_id": cfg["client_id"], "client_secret": cfg["client_secret"], "grant_type": "refresh_token", "refresh_token": refresh_token})
        body = response.json() if response.content else {}
    except (httpx.HTTPError, ValueError): return "transient", None
    if body.get("error") in TERMINAL: return "terminal", None
    if response.status_code == 200 and isinstance(body.get("access_token"), str) and body["access_token"]: return "ok", body
    return "transient", None
async def access_token(uid, identifier, force=False):
    def live():
        row = connection(uid, identifier, any_status=True)
        if row["status"] == "reconnect_required": raise GitHubError("reconnect_required", "Reconnect this GitHub account on the GitHub accounts card.", 401)
        if row["status"] != "connected": raise GitHubError("connection_missing", "That GitHub account is disconnected or unavailable.", 404)
        return row
    live()
    lock = _locks.setdefault((uid, identifier), asyncio.Lock())
    async with lock:
        row = live()  # re-read inside the lock: another request may already have refreshed
        sealed_before = row["tokens"]
        if not sealed_before: raise GitHubError("reconnect_required", "Reconnect this GitHub account on the GitHub accounts card.", 401)
        tokens = unseal(sealed_before)
        if tokens.get("expires_at") is None and not force: return tokens["access_token"]
        if not force and tokens["expires_at"] > time.time() + POLICY["refreshMarginSeconds"]: return tokens["access_token"]
        if not tokens.get("refresh_token"):
            mark_reconnect(uid, identifier); raise GitHubError("reconnect_required", "Reconnect this GitHub account on the GitHub accounts card.", 401)
        outcome, body = "transient", None
        for delay in (0.0,) + RETRY_DELAYS:
            if delay: await asyncio.sleep(delay)
            outcome, body = await _refresh_request(tokens["refresh_token"])
            if outcome != "transient": break
        if outcome == "terminal":
            mark_reconnect(uid, identifier)
            raise GitHubError("reconnect_required", "GitHub ended this connection. Reconnect this GitHub account on the GitHub accounts card.", 401)
        if outcome == "transient":
            if not force and tokens.get("expires_at") and tokens["expires_at"] > time.time() + 10: return tokens["access_token"]
            raise GitHubError("mcp_unavailable", "GitHub’s sign-in service is unavailable right now. No result was confirmed.", 503)
        try: expires_at = _lifetime(body)
        except (TypeError, ValueError): expires_at = time.time() + 8 * 3600
        rotated = body.get("refresh_token") if isinstance(body.get("refresh_token"), str) and body["refresh_token"] else tokens["refresh_token"]
        fresh = {"access_token": body["access_token"], "refresh_token": rotated, "expires_at": expires_at}
        sealed = seal(fresh)
        # Compare-and-swap on the sealed blob, not the revision: a refresh must not void pending reviews.
        with database() as db:
            changed = db.execute("UPDATE github_connections SET tokens=?,token_expires_at=?,updated_at=? WHERE uid=? AND id=? AND tokens=? AND status='connected'",
                                 (sealed, expires_at, time.time(), uid, identifier, sealed_before)).rowcount
            if not changed:
                state = db.execute("SELECT status FROM github_connections WHERE uid=? AND id=?", (uid, identifier)).fetchone()
                if not state or state["status"] != "connected": raise GitHubError("connection_changed", "This GitHub connection changed. Review the account and retry.", 409)
                db.execute("UPDATE github_connections SET tokens=?,token_expires_at=?,updated_at=? WHERE uid=? AND id=? AND status='connected'", (sealed, expires_at, time.time(), uid, identifier))
        return fresh["access_token"]
async def installations(uid, identifier):
    """Where the Orbit app is installed for this user (GET /user/installations), as {account, type, repositorySelection}."""
    try:
        token = await access_token(uid, identifier)
        async with client() as http:
            response = await http.get(f"{api_base()}/user/installations", headers={**API_HEADERS, "Authorization": f"Bearer {token}"})
        if response.status_code != 200: return None
        return [{"account": str(item["account"]["login"])[:100], "type": str(item["account"].get("type", ""))[:40], "repositorySelection": str(item.get("repository_selection", ""))[:20]}
                for item in response.json().get("installations", [])[:50] if isinstance(item, dict) and isinstance(item.get("account"), dict)]
    except (GitHubError, httpx.HTTPError, ValueError, KeyError, TypeError): return None
async def disconnect(uid, identifier):
    row = connection(uid, identifier, any_status=True)
    tokens = unseal(row["tokens"]) if row["tokens"] else None
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE github_connections SET tokens=NULL,status='disconnected',revision=revision+1,updated_at=? WHERE uid=? AND id=?", (time.time(), uid, identifier))
        db.execute("UPDATE github_actions SET status='cancelled',updated_at=? WHERE uid=? AND connection_id=? AND status='pending'", (time.time(), uid, identifier))
        db.execute("COMMIT")
    from . import transport
    transport.invalidate(uid, identifier)
    revoked = False
    if tokens:
        try:
            cfg = app()
            async with client(auth=(cfg["client_id"], cfg["client_secret"])) as http:
                response = await http.request("DELETE", f"{api_base()}/applications/{cfg['client_id']}/grant", headers=API_HEADERS, json={"access_token": tokens["access_token"]})
            revoked = response.status_code in (204, 404)
        except (GitHubError, httpx.HTTPError): revoked = False
    return {"status": "disconnected", "revoked": revoked,
            "message": "This GitHub account is disconnected from Orbit." + ("" if revoked else " You can also revoke Orbit on GitHub under Settings → Applications.")}
