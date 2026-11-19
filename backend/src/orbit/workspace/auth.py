import asyncio
import base64
import hashlib
import json
import secrets
import time
from uuid import uuid4
from urllib.parse import urlencode
import httpx
from google.oauth2 import id_token
from google.auth.exceptions import GoogleAuthError
from orbit.accounts import verification_request
from .config import AUTH_URL, TOKEN_URL, SERVICES, WorkspaceError, client_config, cipher, seal, unseal
from .store import database, connection, public_connection
from .catalog_cache import invalidate

_locks = {}

def start(uid, services, expected=None, label=""):
    cfg = client_config(); cipher()
    existing = connection(uid, expected) if expected else None
    state, verifier, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    requested = set(services)
    if existing: requested |= set(json.loads(existing["services"]))
    scopes = sorted({"openid", "email", "profile"} | {scope for name in requested for scope in SERVICES[name]["scopes"]})
    payload = {"verifier": verifier, "nonce": nonce, "services": sorted(requested), "expectedSubject": existing["subject"] if existing else None, "label": label.strip()[:80]}
    with database() as db:
        count = db.execute("SELECT COUNT(*) FROM google_oauth_states WHERE uid=?", (uid,)).fetchone()[0]
        if count >= 10: raise WorkspaceError("too_many_attempts", "Finish or wait for the existing Google connection attempts before starting another.", 429)
        db.execute("INSERT INTO google_oauth_states VALUES (?,?,?,?)", (hashlib.sha256(state.encode()).hexdigest(),uid,seal(payload),time.time()+600))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "response_type": "code", "scope": " ".join(scopes), "state": state,
             "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account", "include_granted_scopes": "true"}
    return {"authorizationUrl": AUTH_URL+"?"+urlencode(query), "expiresIn": 600}

async def exchange_code(code, state, error=None):
    digest = hashlib.sha256(state.encode()).hexdigest()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM google_oauth_states WHERE digest=? AND expires_at>?", (digest,time.time())).fetchone()
        if row is None: db.execute("ROLLBACK"); raise WorkspaceError("invalid_state", "This Google connection link expired or was already used.")
        db.execute("DELETE FROM google_oauth_states WHERE digest=?", (digest,)); db.execute("COMMIT")
    if error or not code: raise WorkspaceError("authorization_declined", "Google account connection was cancelled. Existing connections are unchanged.")
    cfg = client_config(); payload = unseal(row["payload"])
    try:
        async with httpx.AsyncClient(timeout=20,follow_redirects=False) as client:
            response = await client.post(TOKEN_URL,data={"grant_type":"authorization_code","code":code,"redirect_uri":cfg["redirect_uri"],"client_id":cfg["client_id"],"client_secret":cfg["client_secret"],"code_verifier":payload["verifier"]})
            response.raise_for_status(); tokens = response.json()
        claims = await asyncio.to_thread(id_token.verify_oauth2_token, tokens["id_token"], verification_request(), cfg["client_id"])
        if claims.get("nonce") != payload["nonce"] or claims.get("email_verified") is not True: raise ValueError("Invalid Google identity claims")
        if not isinstance(claims.get("sub"),str) or not claims["sub"] or not isinstance(claims.get("email"),str): raise ValueError("Invalid Google identity")
        if not isinstance(tokens.get("access_token"),str) or not tokens["access_token"]: raise ValueError("Missing access token")
        expires_in = int(tokens.get("expires_in",3600))
        if not 1 <= expires_in <= 86400: raise ValueError("Invalid token lifetime")
    except (httpx.HTTPError, GoogleAuthError, ValueError, TypeError, KeyError, OverflowError):
        raise WorkspaceError("authorization_failed", "Google could not verify this account connection. Try connecting again.", 400)
    if payload["expectedSubject"] and claims["sub"] != payload["expectedSubject"]:
        raise WorkspaceError("wrong_account", "Choose the same Google account when reconnecting. Use Add account for another identity.")
    scopes = set(tokens.get("scope", "").split())
    services = [name for name in payload["services"] if set(SERVICES[name]["scopes"]).issubset(scopes)]
    if not services: raise WorkspaceError("scope_required", "Google did not grant the requested service permissions. Reconnect and review consent.", 403)
    now = time.time()
    tokens = {key:tokens[key] for key in ("access_token","refresh_token","scope") if key in tokens}
    tokens["expires_at"] = now + expires_in
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM google_connections WHERE uid=? AND subject=?", (row["uid"],claims["sub"])).fetchone()
        if old:
            services = sorted(set(services) | {name for name in json.loads(old["services"]) if set(SERVICES[name]["scopes"]).issubset(scopes)})
        if old and old["tokens"] and not tokens.get("refresh_token"):
            tokens["refresh_token"] = unseal(old["tokens"]).get("refresh_token")
        if not tokens.get("refresh_token"):
            db.execute("ROLLBACK"); raise WorkspaceError("offline_grant_required", "Google did not return a reusable connection. Reconnect with consent and offline access.")
        identifier = old["id"] if old else str(uuid4())
        label = payload["label"] or (old["label"] if old else claims["email"])
        db.execute("INSERT INTO google_connections VALUES (?,?,?,?,?,?,?,?,?,'connected',?,?) ON CONFLICT(uid,subject) DO UPDATE SET email=excluded.email,label=excluded.label,scopes=excluded.scopes,services=excluded.services,tokens=excluded.tokens,revision=google_connections.revision+1,status='connected',updated_at=excluded.updated_at",
                   (row["uid"],identifier,claims["sub"],claims["email"],label,json.dumps(sorted(scopes)),json.dumps(services),seal(tokens),1,now,now))
        db.execute("COMMIT")
    invalidate(row["uid"],identifier)
    return public_connection(connection(row["uid"],identifier))

async def access_token(uid, identifier):
    connection(uid,identifier)
    lock = _locks.setdefault((uid,identifier),asyncio.Lock())
    async with lock:
        row = connection(uid,identifier); tokens = unseal(row["tokens"])
        if tokens.get("expires_at",0) > time.time()+60: return tokens["access_token"]
        cfg = client_config()
        try:
            async with httpx.AsyncClient(timeout=20,follow_redirects=False) as client:
                response = await client.post(TOKEN_URL,data={"grant_type":"refresh_token","refresh_token":tokens["refresh_token"],"client_id":cfg["client_id"],"client_secret":cfg["client_secret"]})
                response.raise_for_status(); refreshed = response.json()
            tokens.update({"access_token":refreshed["access_token"],"expires_at":time.time()+int(refreshed.get("expires_in",3600))})
        except (httpx.HTTPError,KeyError,ValueError): raise WorkspaceError("reconnect_required", "This Google account needs to be reconnected.", 401)
        with database() as db:
            changed = db.execute("UPDATE google_connections SET tokens=?,updated_at=? WHERE uid=? AND id=? AND revision=? AND status='connected'", (seal(tokens),time.time(),uid,identifier,row["revision"])).rowcount
            if not changed: raise WorkspaceError("connection_changed", "This Google connection changed. Review the account and retry.", 409)
        return tokens["access_token"]

def disconnect(uid, identifier):
    connection(uid,identifier)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE google_connections SET tokens=NULL,status='disconnected',revision=revision+1,updated_at=? WHERE uid=? AND id=?",(time.time(),uid,identifier))
        db.execute("UPDATE workspace_actions SET status='cancelled',updated_at=? WHERE uid=? AND connection_id=? AND status='pending'",(time.time(),uid,identifier))
        db.execute("COMMIT")
    invalidate(uid,identifier)
    return {"status":"disconnected", "message":"This account is disconnected from Orbit. Other Google accounts remain connected."}
