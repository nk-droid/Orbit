"""Gmail send through the REST API (design §6): strict MIME, an Orbit review, a 10 second undo, and reconciliation of uncertain sends.

Neither Google's Gmail MCP server nor Orbit's REST tools expose sending as a model tool, so Orbit creates and sends a draft with the `gmail.compose` scope it already holds.
Nothing is created at Google until the undo window closes. An uncertain send is `unknown` and is never repeated automatically.
"""
import asyncio
import base64
import json
import os
import re
import time
from email.message import EmailMessage
from email.policy import SMTP
from uuid import uuid4
import httpx
from orbit import confirmations
from . import auth, gateway
from .config import WorkspaceError, seal, unseal
from .intents import ADDRESS, LIMITS, mcp_read
from .screening import screen
from .store import action, connection, database

BUILDER = "orbit.gmail.send.v1"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
HTTP = {"factory": None}  # tests set this to build a client over httpx.MockTransport
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")  # C0, DEL, C1 (incl. NEL \x85), and Unicode line/paragraph separators: everything str.splitlines() breaks on
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
def undo_seconds() -> float: return float(os.getenv("ORBIT_GMAIL_UNDO_SECONDS", LIMITS["undoSeconds"]))
def send_mode() -> str: return os.getenv("ORBIT_GMAIL_SEND", "send")  # "draft_only" is decision D1's alternative

# ---------- the message ----------
def invalid(message: str) -> WorkspaceError: return WorkspaceError("invalid_email", message, 422)
def addresses(values, label: str) -> list[str]:
    out = []
    for value in values or []:
        if not isinstance(value, str) or CONTROL.search(value): raise invalid(f"A {label} address contains a line break or control character.")
        value = value.strip()
        if not ADDRESS.fullmatch(value): raise invalid(f"“{value[:60]}” isn't a valid email address. Use plain addresses such as name@example.com.")
        out.append(value)
    return out
def check(to, cc, subject, body, reply_id):
    to, cc = addresses(to, "To"), addresses(cc, "Cc")
    everyone = [a.lower() for a in to + cc]
    if not to: raise invalid("Add at least one recipient.")
    if len(everyone) != len(set(everyone)): raise invalid("An address is listed more than once.")
    if len(everyone) > LIMITS["recipients"]: raise invalid(f"Orbit sends to at most {LIMITS['recipients']} people at a time.")
    if not isinstance(subject, str) or CONTROL.search(subject): raise invalid("The subject can't contain line breaks or control characters.")
    subject = subject.strip()
    if not subject or len(subject) > LIMITS["subject"]: raise invalid(f"The subject needs 1 to {LIMITS['subject']} characters.")
    if not isinstance(body, str) or not body.strip() or "\x00" in body or len(body.encode("utf-8")) > LIMITS["bodyBytes"]: raise invalid("The message needs text of up to 100 kB.")
    if reply_id is not None and not ID.fullmatch(reply_id): raise invalid("That reply target isn't a valid message ID.")
    return to, cc, subject, body
def build(sender: str, to, cc, subject, body, message_id: str, in_reply_to=None, references=None) -> EmailMessage:
    """The only place a message is built. Header values were already checked; EmailMessage with the SMTP policy refuses newlines in headers as a second line of defence."""
    message = EmailMessage(policy=SMTP)
    message["From"] = sender; message["To"] = ", ".join(to)
    if cc: message["Cc"] = ", ".join(cc)
    message["Subject"] = subject; message["Message-ID"] = message_id
    if in_reply_to: message["In-Reply-To"] = in_reply_to
    if references: message["References"] = references
    message.set_content(body, subtype="plain", charset="utf-8")
    return message
def raw(message: EmailMessage) -> str: return base64.urlsafe_b64encode(message.as_bytes()).decode()
def message_id(identifier: str, sender: str) -> str: return f"<orbit.{identifier}@{sender.rsplit('@', 1)[1]}>"

# ---------- Gmail REST ----------
def http(token: str) -> httpx.AsyncClient:
    if HTTP["factory"]: return HTTP["factory"](token)
    return httpx.AsyncClient(base_url=API, headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(20, read=30), follow_redirects=False)
async def reply_headers(uid, row, original: str) -> dict:
    token = await auth.access_token(uid, row["id"])
    try:
        async with http(token) as client:
            response = await client.get(f"/messages/{original}", params=[("format", "metadata"), ("metadataHeaders", "Message-ID"), ("metadataHeaders", "References"), ("metadataHeaders", "Subject")])
    except httpx.HTTPError: raise WorkspaceError("reply_unavailable", "Orbit couldn't read the message to reply to. Nothing was prepared.", 502) from None
    if response.status_code != 200: raise WorkspaceError("reply_unavailable", "Orbit couldn't read the message to reply to. Nothing was prepared.", 502)
    data = response.json(); headers = {h.get("name", "").lower(): str(h.get("value", "")) for h in (data.get("payload") or {}).get("headers", [])}
    target = headers.get("message-id", "").strip()
    if not target or CONTROL.search(target) or not re.fullmatch(r"<[^<>\s]{1,300}>", target): raise WorkspaceError("reply_unavailable", "That message has no usable Message-ID to reply to.", 409)
    chain = " ".join(x for x in (headers.get("references", "").strip(), target) if x)
    if CONTROL.search(chain.replace(" ", "")): chain = target
    return {"inReplyTo": target, "references": chain[-900:], "threadId": data.get("threadId") if isinstance(data.get("threadId"), str) else None}
async def first_time(uid, row, recipients) -> list[str]:
    """Recipients with no recent mail with this account. One search for all of them; an address that doesn't appear is flagged."""
    query = " OR ".join(f"from:{a} OR to:{a} OR cc:{a}" for a in recipients)
    try: data = await mcp_read(uid, row, "gmail", "search_threads", {"query": query, "pageSize": LIMITS["scanThreads"]})
    except WorkspaceError as error:
        if error.detail["code"] in ("unsupported", "google_error", "mcp_unavailable", "content_blocked"): return list(recipients)  # can't tell: flag everyone
        raise
    seen = set()
    for thread in data.get("threads") or []:
        for message in thread.get("messages") or []:
            if not isinstance(message, dict): continue
            for field in ("sender", "toRecipients", "ccRecipients"):
                for value in ([message[field]] if isinstance(message.get(field), str) else message.get(field) or []):
                    seen.update(a.lower() for a in re.findall(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", str(value)))
    return [a for a in recipients if a.lower() not in seen]

# ---------- prepare, send, undo, check ----------
async def prepare(uid, row, params, operation_id) -> dict:
    to, cc, subject, body = check(params.get("to"), params.get("cc"), params.get("subject"), params.get("body"), params.get("replyToMessageId"))
    sender = row["email"]
    reply = await reply_headers(uid, row, params["replyToMessageId"]) if params.get("replyToMessageId") else None
    arguments = {"to": to, "cc": cc, "subject": subject, "body": body, "replyToMessageId": params.get("replyToMessageId")}
    fingerprint = gateway.digest({"connection": row["id"], "tool": gateway.SEND_TOOL, "arguments": arguments})
    with database() as db: old = db.execute("SELECT * FROM workspace_actions WHERE uid=? AND operation_id=?", (uid, str(operation_id))).fetchone()
    if old:
        if old["request_hash"] != fingerprint: raise WorkspaceError("operation_reused", "This request ID was already used for a different email.", 409)
        return {"status": "task", "action": gateway.reconcile(old)}
    flags = await first_time(uid, row, to + cc)
    payload = {"arguments": arguments, "emailPreview": {"from": sender, "to": ", ".join(to), "cc": ", ".join(cc), "bcc": "", "subject": subject, "body": body, "attachments": []},
               "firstTime": flags, "reply": reply and {"threadId": reply["threadId"]}, "sendMode": send_mode(),
               "approvalPrompt": confirmations.prompt("gmailSend", recipients=", ".join(to + cc))}
    screen(payload)
    identifier = str(uuid4()); now = time.time()
    binding = gateway.digest({"connectionId": row["id"], "connectionRevision": row["revision"], "from": sender, "to": to, "cc": cc, "subject": subject, "body": body, "replyTo": params.get("replyToMessageId")})
    with database() as db:
        db.execute("INSERT INTO workspace_actions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,?,?,?,?)", (uid, identifier, str(operation_id), fingerprint, row["id"], row["revision"], "gmail", gateway.SEND_TOOL, seal({**payload, "_reply": reply}), BUILDER, binding, 0, "pending", None, now, now, now + 600))
    return {"status": "task", "action": gateway.reconcile(action(uid, identifier))}
def _track(task):
    gateway._jobs.add(task); task.add_done_callback(gateway._jobs.discard)
async def approve(uid, row, via="card") -> dict:
    """Tapping Send: the first request with the matching digest schedules the send; every other request is a no-op."""
    now = time.time(); wait = undo_seconds()
    with database() as db:
        changed = db.execute("UPDATE workspace_actions SET status='sending_scheduled',process_id=?,result=?,updated_at=? WHERE uid=? AND id=? AND status='pending' AND expires_at>?", (gateway.PROCESS_ID, seal({"undoUntil": now + wait, "undoSeconds": wait}), now, uid, row["id"], now)).rowcount
    if changed: gateway.record_via(uid, row["id"], "approvedVia", via); _track(asyncio.create_task(_run(uid, row["id"], wait)))
    return {"status": "task", "action": gateway.reconcile(action(uid, row["id"]))}
def undo(uid, identifier, via="card") -> dict:
    with database() as db:
        changed = db.execute("UPDATE workspace_actions SET status='cancelled',result=NULL,updated_at=? WHERE uid=? AND id=? AND status='sending_scheduled'", (time.time(), uid, identifier)).rowcount
    if not changed: raise WorkspaceError("already_started", "This email is already being sent. Check Gmail for the result.", 409)
    gateway.record_via(uid, identifier, "decidedVia", via)
    return {"status": "task", "action": gateway.reconcile(action(uid, identifier))}
def finish(uid, identifier, status, value, expected=("sending",)):
    marks = ",".join("?" * len(expected))
    with database() as db: return db.execute(f"UPDATE workspace_actions SET status=?,result=?,updated_at=? WHERE uid=? AND id=? AND status IN ({marks}) AND process_id=?", (status, seal(value), time.time(), uid, identifier, *expected, gateway.PROCESS_ID)).rowcount
def link(thread_id): return f"https://mail.google.com/mail/#all/{thread_id}"
async def _run(uid, identifier, wait):
    await asyncio.sleep(wait)
    with database() as db:
        go = db.execute("UPDATE workspace_actions SET status='sending',result=NULL,updated_at=? WHERE uid=? AND id=? AND status='sending_scheduled' AND process_id=?", (time.time(), uid, identifier, gateway.PROCESS_ID)).rowcount
    if not go: return  # undone (or the server restarted): nothing was created at Google
    row = action(uid, identifier); payload = unseal(row["payload"]); args = payload["arguments"]; reply = payload.get("_reply") or {}
    try:
        account = connection(uid, row["connection_id"])
        if account["revision"] != row["connection_revision"]: raise WorkspaceError("connection_changed", "The selected Google account changed before sending. Nothing was sent.", 409)
        token = await auth.access_token(uid, row["connection_id"])
    except WorkspaceError as error:
        finish(uid, identifier, "failed", {"message": error.detail["message"], "sent": False}); return
    mid = message_id(identifier, account["email"])
    message = build(account["email"], args["to"], args["cc"], args["subject"], args["body"], mid, reply.get("inReplyTo"), reply.get("references"))
    body = {"message": {"raw": raw(message), **({"threadId": reply["threadId"]} if reply.get("threadId") else {})}}
    try:
        async with http(token) as client:
            try: created = await client.post("/drafts", json=body)
            except httpx.HTTPError: finish(uid, identifier, "failed", {"message": "Orbit couldn't reach Gmail. Nothing was sent.", "sent": False, "messageIdHeader": mid}); return
            if created.status_code != 200 or not isinstance(created.json().get("id"), str):
                finish(uid, identifier, "failed", {"message": "Gmail didn't accept the draft. Nothing was sent.", "sent": False}); return
            draft_id = created.json()["id"]
            if send_mode() == "draft_only":
                finish(uid, identifier, "succeeded", {"sent": False, "draftId": draft_id, "openUrl": "https://mail.google.com/mail/#drafts", "message": "Draft created in Gmail. Open it to send."}); return
            try: sent = await client.post("/drafts/send", json={"id": draft_id})
            except httpx.HTTPError: finish(uid, identifier, "unknown", {"message": "The connection dropped while sending. Check Gmail before trying again.", "draftId": draft_id, "messageIdHeader": mid}); return
            if sent.status_code >= 500 or sent.status_code == 429: finish(uid, identifier, "unknown", {"message": "Gmail didn't confirm the send. Check Gmail before trying again.", "draftId": draft_id, "messageIdHeader": mid}); return
            if sent.status_code != 200: finish(uid, identifier, "failed", {"message": "Gmail refused to send this email. The draft was kept.", "sent": False, "draftId": draft_id, "openUrl": "https://mail.google.com/mail/#drafts"}); return
            data = sent.json(); thread = data.get("threadId") or reply.get("threadId") or ""
            finish(uid, identifier, "succeeded", {"sent": True, "messageId": data.get("id"), "threadId": thread, "openUrl": link(thread) if thread else "https://mail.google.com/mail/#sent", "messageIdHeader": mid})
    except asyncio.CancelledError:
        finish(uid, identifier, "unknown", {"message": "The server stopped while this email was being sent. Check Gmail before trying again."}); raise
    except Exception:
        finish(uid, identifier, "unknown", {"message": "No Gmail result was confirmed. Check Gmail before trying again."})
async def check_gmail(uid, identifier) -> dict:
    """Look the Orbit Message-ID up in Gmail. Only an `unknown` email changes, and never by sending again."""
    row = action(uid, identifier)
    if row["tool"] != gateway.SEND_TOOL: raise WorkspaceError("not_a_send", "That task isn't an email.", 400)
    current = gateway.reconcile(row)
    if current["status"] != "unknown": return {"status": "task", "action": current}
    value = unseal(row["result"]) if row["result"] else {}
    mid = value.get("messageIdHeader") or message_id(identifier, connection(uid, row["connection_id"])["email"])
    token = await auth.access_token(uid, row["connection_id"])
    query = f"rfc822msgid:{mid.strip('<>')}"
    try:
        async with http(token) as client:
            sent = await client.get("/messages", params={"q": query, "labelIds": "SENT", "maxResults": 5})
            drafts = await client.get("/drafts", params={"q": query, "maxResults": 5})
    except httpx.HTTPError: raise WorkspaceError("gmail_unreachable", "Orbit couldn't reach Gmail to check. Try again in a moment.", 502) from None
    if sent.status_code != 200 or drafts.status_code != 200: raise WorkspaceError("gmail_unreachable", "Gmail couldn't be checked right now. Try again in a moment.", 502)
    found = (sent.json().get("messages") or [])
    with database() as db:
        if found:
            thread = found[0].get("threadId") or ""
            db.execute("UPDATE workspace_actions SET status='succeeded',result=?,updated_at=? WHERE uid=? AND id=? AND status='unknown'", (seal({"sent": True, "messageId": found[0].get("id"), "threadId": thread, "openUrl": link(thread) if thread else "https://mail.google.com/mail/#sent", "reconciled": True, "messageIdHeader": mid}), time.time(), uid, identifier))
        elif drafts.json().get("drafts"):
            db.execute("UPDATE workspace_actions SET status='failed',result=?,updated_at=? WHERE uid=? AND id=? AND status='unknown'", (seal({"sent": False, "reconciled": True, "message": "Gmail shows this email was not sent. The draft was kept.", "draftId": drafts.json()["drafts"][0].get("id"), "openUrl": "https://mail.google.com/mail/#drafts", "messageIdHeader": mid}), time.time(), uid, identifier))
        else:
            db.execute("UPDATE workspace_actions SET result=?,updated_at=? WHERE uid=? AND id=? AND status='unknown'", (seal({**value, "checkedAt": time.time(), "message": "Gmail doesn't show this email in Sent or Drafts yet. It may still be processing; check again shortly.", "messageIdHeader": mid}), time.time(), uid, identifier))
    return {"status": "task", "action": gateway.reconcile(action(uid, identifier))}
