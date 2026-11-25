"""Curated one-step requests on top of the generic gateway (design §5): intent -> MCP tool, typed result, no discovery round trips."""
import asyncio
import html
import json
import re
import time
from email.utils import parseaddr
from html.parser import HTMLParser
from orbit import richtext
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from orbit.maps.client import conform, schema_hash
from . import gateway, transport
from .config import ROOT, WorkspaceError
from .display import clean
from .screening import screen
from .store import connection, database, resolve_connection

CONFIG = json.loads((ROOT / "shared/config/workspace-intents.json").read_text())
LIMITS = CONFIG["limits"]
INTENTS = CONFIG["intents"]
FIXTURES = {name: json.loads((ROOT / f"shared/fixtures/mcp-schemas/{name}.json").read_text()) for name in ("gmail", "chat")}
EXPECTED = {name: {row["name"]: row["schemaHash"] for row in value["tools"]} for name, value in FIXTURES.items()}
def unsupported(reason: str) -> dict: return {"status": "unsupported", "reason": reason, "message": reason + " Use operation=tools and call for this request instead.", "untrustedData": True}

# ---------- parameters and argument templates ----------
def params(spec: dict, raw: dict) -> dict:
    if not isinstance(raw, dict): raise WorkspaceError("invalid_params", "paramsJson must be a JSON object.", 422)
    declared = spec["params"]
    if set(raw) - set(declared): raise WorkspaceError("invalid_params", "Unsupported parameter: " + ", ".join(sorted(set(raw) - set(declared))), 422)
    out = {}
    for name, rule in declared.items():
        value = raw.get(name)
        if value is None or value == "":
            if rule.get("required"): raise WorkspaceError("invalid_params", f"{name} is required.", 422)
            if "default" in rule: out[name] = rule["default"]
            continue
        kind = rule["type"]
        if kind == "string":
            if not isinstance(value, str): raise WorkspaceError("invalid_params", f"{name} must be text.", 422)
            value = value.strip()
            if not value and rule.get("required"): raise WorkspaceError("invalid_params", f"{name} is required.", 422)
            if len(value) > rule.get("max", 1000): raise WorkspaceError("invalid_params", f"{name} is too long.", 422)
            if rule.get("pattern") and not re.fullmatch(rule["pattern"], value): raise WorkspaceError("invalid_params", f"{name} isn't in the expected form.", 422)
        elif kind == "integer":
            if isinstance(value, bool) or not isinstance(value, int) or not rule.get("min", -10**9) <= value <= rule.get("max", 10**9): raise WorkspaceError("invalid_params", f"{name} must be a whole number from {rule.get('min')} to {rule.get('max')}.", 422)
        elif kind == "array":
            if not isinstance(value, list) or len(value) > rule.get("max", 20) or not all(isinstance(item, str) for item in value): raise WorkspaceError("invalid_params", f"{name} must be a short list of text.", 422)
        out[name] = value
    return out
def fill(template, values):
    """Replaces "{name}" placeholders. A whole-string placeholder keeps the value's type; one with no value drops its key or list entry."""
    if isinstance(template, dict):
        built = {key: fill(item, values) for key, item in template.items()}
        return {key: item for key, item in built.items() if item is not None}
    if isinstance(template, list): return [item for item in (fill(entry, values) for entry in template) if item is not None]
    if isinstance(template, str):
        whole = re.fullmatch(r"\{(\w+)\}", template)
        if whole: return values.get(whole.group(1))
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), "")).replace('"', ""), template)
    return template

# ---------- the MCP call ----------
def check_schema(service, tool):
    live = schema_hash(tool.inputSchema)
    if live != EXPECTED[service].get(tool.name) and FIXTURES[service].get("recorded"):
        raise WorkspaceError("unsupported", f"Google changed the {tool.name} tool's fields.", 409)
async def mcp_read(uid, row, service, tool_name, args):
    try: tool = await gateway.get_tool(uid, row, service, tool_name)
    except WorkspaceError as error:
        if error.detail["code"] == "tool_missing": raise WorkspaceError("unsupported", f"Google no longer offers {tool_name}.", 409) from None
        raise
    check_schema(service, tool)
    args = conform(args, tool.inputSchema)
    try: gateway.validate_schema(tool.inputSchema, args)
    except WorkspaceError: gateway.invalidate(uid, row["id"]); raise WorkspaceError("unsupported", f"Orbit's {tool_name} request doesn't match Google's current tool fields.", 409) from None
    screen(args)
    result = await asyncio.wait_for(transport.call(uid, row["id"], service, tool_name, args, None), timeout=25)
    value = transport.public_result(result)
    if value["isError"]: raise WorkspaceError("google_error", ((value.get("content") or [{}])[0].get("text") or "Google could not answer that request.")[:300], 502)
    data = value.get("structuredContent")
    if not isinstance(data, dict) or not data:
        text = (value.get("content") or [{}])[0].get("text", "")
        try: data = json.loads(text)
        except ValueError: data = {}
    return data if isinstance(data, dict) else {}

# ---------- shaping ----------
class _Text(HTMLParser):
    """HTML to plain text with no remote content: scripts, styles and images are dropped, links keep only their text."""
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "blockquote"}
    def __init__(self): super().__init__(convert_charrefs=True); self.out, self.skip = [], 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "title"): self.skip += 1
        elif tag in self.BLOCK: self.out.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "title") and self.skip: self.skip -= 1
        elif tag in self.BLOCK: self.out.append("\n")
    def handle_data(self, data):
        if not self.skip: self.out.append(data)
def html_to_text(value: str) -> str:
    parser = _Text()
    try: parser.feed(value); parser.close()
    except Exception: return re.sub(r"<[^>]*>", " ", html.unescape(value))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", "".join(parser.out))).strip()
ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
def person(value) -> dict:
    """A header value's display name and address. Only a well-formed address counts; nothing is ever completed or guessed."""
    name, address = parseaddr(clean(value))
    return {"name": clean(name)[:80], "email": address.lower() if ADDRESS.fullmatch(address) else ""}
def threads(data, own=""):
    rows = []
    for thread in (data.get("threads") or [])[: LIMITS["max"]]:
        messages = [m for m in (thread.get("messages") or []) if isinstance(m, dict)]
        if not messages: continue
        last = messages[-1]; first = messages[0]
        labels = {label for m in messages for label in (m.get("labelIds") or [])}
        sender = person(last.get("sender"))
        rows.append({"threadId": str(thread.get("id", ""))[:64], "messageId": str(last.get("id", ""))[:64], "from": sender, "subject": clean(first.get("subject") or last.get("subject")) [:200] or "(no subject)",
                     "snippet": clean(last.get("snippet"))[: LIMITS["snippet"]], "date": str(last.get("date") or "")[:40], "unread": "UNREAD" in labels, "messages": len(messages)})
    return {"kind": "mail_list", "threads": rows, "estimate": str(data.get("resultCountEstimate") or ""), **({"empty": "No matching emails."} if not rows else {})}
def thread(data):
    messages = []
    for message in [m for m in (data.get("messages") or []) if isinstance(m, dict)][-10:]:
        body = message.get("plaintextBody") or html_to_text(message.get("htmlBody") or "") or message.get("snippet") or ""
        # The card renders the HTML through the allow-list when there is one (quoted history collapsed, no images loaded).
        doc = richtext.from_html(message["htmlBody"][:200_000]) if isinstance(message.get("htmlBody"), str) and message["htmlBody"].strip() else richtext.from_plain(str(body)[: LIMITS["body"]])
        messages.append({"messageId": str(message.get("id", ""))[:64], "from": person(message.get("sender")), "to": [person(x) for x in (message.get("toRecipients") or [])[:10]], "cc": [person(x) for x in (message.get("ccRecipients") or [])[:10]],
                         "subject": clean(message.get("subject"))[:200], "date": str(message.get("date") or "")[:40], "text": str(body)[: LIMITS["body"]], "doc": doc, "attachments": [str(a.get("filename", ""))[:100] for a in (message.get("attachments") or []) if isinstance(a, dict)][:10],
                         "files": [{"name": str(a.get("filename", ""))[:200], "mimeType": str(a.get("mimeType") or "")[:120], "size": a.get("size") if isinstance(a.get("size"), int) else None,
                                    "messageId": str(message.get("id", ""))[:64],
                                    # Gmail issues a new attachmentId on every fetch; the part's position is stable, so the card gets that.
                                    "attachmentId": ("p_" + str(a["partId"]).replace(".", "_")) if a.get("partId") not in (None, "") else str(a.get("attachmentId"))[:512]}
                                   for a in (message.get("attachments") or []) if isinstance(a, dict) and (a.get("attachmentId") or a.get("partId"))][:10]})
    return {"kind": "mail_thread", "threadId": str(data.get("id", ""))[:64], "messages": messages}
def recipients(data, query: str, own: str):
    tokens = [t for t in re.split(r"[\s@._-]+", query.lower()) if len(t) > 1]
    found = {}
    for t_index, item in enumerate(data.get("threads") or []):
        for message in item.get("messages") or []:
            if not isinstance(message, dict): continue
            for field in ("sender", "toRecipients", "ccRecipients"):
                values = message.get(field) or []
                for value in ([values] if isinstance(values, str) else values):
                    who = person(value)
                    if not who["email"] or who["email"] == own.lower(): continue
                    haystack = (who["name"] + " " + who["email"]).lower()
                    if tokens and not all(token in haystack for token in tokens): continue  # only people who match the name asked for
                    entry = found.setdefault(who["email"], {"name": who["name"], "email": who["email"], "lastContact": str(message.get("date") or "")[:40], "threads": set()})
                    entry["threads"].add(item.get("id", t_index)); entry["name"] = entry["name"] or who["name"]
    rows = sorted(found.values(), key=lambda e: (-len(e["threads"]), e["email"]))[: LIMITS["candidates"]]
    return {"kind": "recipients", "query": query, "candidates": [{"name": e["name"], "email": e["email"], "lastContact": e["lastContact"], "threadCount": len(e["threads"])} for e in rows]}
def conversations(data, uid, connection_id):
    rows = []
    for item in (data.get("conversations") or [])[:20]:
        if not isinstance(item, dict) or not isinstance(item.get("conversationId"), str): continue
        rows.append({"conversationId": item["conversationId"][:128], "name": clean(item.get("displayName")) [:120] or item["conversationId"][:120], "type": str(item.get("conversationType") or "")[:30], "lastActive": str(item.get("lastActiveTimestamp") or "")[:40]})
    with database() as db:
        for row in rows: db.execute("INSERT INTO chat_conversations VALUES (?,?,?,?,?) ON CONFLICT(uid,connection_id,conversation_id) DO UPDATE SET name=excluded.name,seen_at=excluded.seen_at", (uid, connection_id, row["conversationId"], row["name"], time.time()))
    return {"kind": "chat_spaces", "conversations": rows}
def chat_messages(data):
    rows = []
    for item in (data.get("messages") or [])[: LIMITS["chatMax"]]:
        if not isinstance(item, dict): continue
        sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
        rows.append({"messageId": str(item.get("messageId") or "")[:200], "threadId": str(item.get("threadId") or "")[:200], "sender": clean(sender.get("displayName") or sender.get("email"))[:80],
                     "text": clean(item.get("plaintextBody"), lines=True)[: LIMITS["chatText"]], "doc": richtext.from_chat(clean(item.get("plaintextBody"), lines=True)[: LIMITS["chatText"]]), "time": str(item.get("createTime") or "")[:40]})
    return {"kind": "chat_messages", "messages": rows, **({"empty": "No messages."} if not rows else {})}
def conversation_name(uid, connection_id, conversation_id):
    with database() as db: row = db.execute("SELECT name FROM chat_conversations WHERE uid=? AND connection_id=? AND conversation_id=?", (uid, connection_id, conversation_id)).fetchone()
    if row is None: raise WorkspaceError("conversation_unknown", "Find the conversation first with chat.spaces so Orbit can show its real name on the review.", 409)
    return row["name"]

# ---------- entry point ----------
async def run(uid: str, body) -> dict:
    spec = INTENTS.get(body.intent or "")
    if spec is None: raise WorkspaceError("unsupported_intent", "Unknown intent. Use one of: " + ", ".join(INTENTS), 422)
    values = params(spec, body.params)
    row = resolve_connection(uid, spec["service"], values.get("connectionId"))
    kind = spec["class"]
    try:
        if kind == "read":
            data = await mcp_read(uid, row, spec["service"], spec["tool"], fill(spec["args"], values))
            name = spec["card"]
            card = (threads(data) if name == "mail_list" else thread(data) if name == "mail_thread" else recipients(data, values["name"], row["email"]) if name == "recipients"
                    else conversations(data, uid, row["id"]) if name == "chat_spaces" else chat_messages(data))
            if name == "mail_thread": card["connectionId"] = row["id"]  # lets the card preview an attachment of this account
            if name == "recipients": card["note"] = "These addresses come only from your own mail. Ask the user which one when there are several or none; never guess."
            screen(card)
            return {"status": "ok", "intent": body.intent, "account": row["email"], "connectionId": row["id"], "card": card, "untrustedData": True, "externalContent": True}
        if kind == "send":
            from . import gmail_send
            return await gmail_send.prepare(uid, row, values, body.operationId)
        try: tool = await gateway.get_tool(uid, row, spec["service"], spec["tool"])
        except WorkspaceError as error:
            if error.detail["code"] == "tool_missing": raise WorkspaceError("unsupported", f"Google no longer offers {spec['tool']}.", 409) from None
            raise
        check_schema(spec["service"], tool)
        request = SimpleNamespace(service=spec["service"], connectionId=row["id"], toolName=spec["tool"], operationId=body.operationId, arguments=conform(fill(spec["args"], values), tool.inputSchema))
        extra = None
        if spec["tool"] == "send_message":
            extra = {"chatPreview": {"conversationId": values["conversationId"], "conversation": conversation_name(uid, row["id"], values["conversationId"]), "threadId": values.get("threadId"), "text": values["text"]}}
        result = await gateway.invoke(uid, request, extra)
        return {**result, "intent": body.intent}
    except WorkspaceError as error:
        if error.detail["code"] == "unsupported": return unsupported(error.detail["message"])
        raise
