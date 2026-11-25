"""File previews for Drive files and Gmail attachments (spec: google-workspace-and-maps, file previews).

A preview is card-only: the model gets a file's name, type and size, never its bytes or text. A preview record binds one
file of one of the user's own connected accounts to a short-lived ID; the card then fetches the content through
GET /api/files/preview/{id} with the user's Firebase ID token. The backend downloads with the account's own Google token
each time, so no Google token reaches a client and nothing is cached on disk.

Kinds the clients render:
- image: PNG, JPEG, GIF, WebP bytes (SVG is not an image here: it can carry scripts).
- pdf: PDF bytes. Google Docs, Sheets and Slides are exported to PDF. Word, PowerPoint and Excel files in Drive are copied
  as a temporary Google file, exported to PDF, and the copy is deleted right away (decision 3).
- doc: Markdown, HTML, plain text, CSV and JSON, rendered by the rich-text pipeline (scripts, styles and remote images are
  dropped; links are kept but never opened automatically).
- other: anything else, shown as its details with an Open link.
"""
import asyncio
import base64
import csv
import io
import json
import time
import uuid
import httpx
from orbit import richtext
from . import auth, rest
from .config import WorkspaceError
from .screening import screen
from .store import connection, database, resolve_connection

MAX_BYTES = 20 * 1024 * 1024
MAX_PARSE_CHARS = 200_000  # text handed to the parsers; the card's own limit is far lower (rich-text.json chars)
MAX_JSON_DEPTH = 50
PARSE_TIMEOUT = 5  # seconds
TTL = 30 * 60
IMAGES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
GOOGLE_EXPORT = {"application/vnd.google-apps.document", "application/vnd.google-apps.spreadsheet", "application/vnd.google-apps.presentation"}
OFFICE = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "application/vnd.google-apps.document",
    "application/msword": "application/vnd.google-apps.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "application/vnd.google-apps.presentation",
    "application/vnd.ms-powerpoint": "application/vnd.google-apps.presentation",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "application/vnd.google-apps.spreadsheet",
    "application/vnd.ms-excel": "application/vnd.google-apps.spreadsheet",
}
TEXT = {"text/markdown": "markdown", "text/x-markdown": "markdown", "text/html": "html", "text/plain": "text", "text/csv": "csv", "application/json": "json"}
EXTENSIONS = {".md": "text/markdown", ".markdown": "text/markdown", ".html": "text/html", ".htm": "text/html", ".txt": "text/plain", ".csv": "text/csv", ".json": "application/json",
              ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".pdf": "application/pdf"}


def _id(value):
    """A path segment for a Drive or Gmail ID; anything else is refused before any request (S1)."""
    try: return rest.seg(value)
    except rest.InvalidId: raise WorkspaceError("invalid_request", "That isn't a valid Google file or message ID.", 422) from None
def table():
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS file_previews (uid TEXT NOT NULL, id TEXT NOT NULL, connection_id TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL,"
                   " name TEXT NOT NULL, mime TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER, open_url TEXT, expires_at REAL NOT NULL, PRIMARY KEY(uid,id))")
        db.execute("DELETE FROM file_previews WHERE expires_at<?", (time.time(),))


def effective_mime(mime, name):
    """Attachments often arrive as application/octet-stream; trust the extension only for the safe text and image types."""
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in ("", "application/octet-stream", "binary/octet-stream"):
        lower = (name or "").lower()
        for ext, guessed in EXTENSIONS.items():
            if lower.endswith(ext): return guessed
    return mime


def kind_of(mime):
    if mime in IMAGES: return "image"
    if mime == "application/pdf" or mime in GOOGLE_EXPORT or mime in OFFICE: return "pdf"
    if mime in TEXT or mime.startswith("text/"): return "doc"
    return "other"


def public(row):
    return {"previewId": row["id"], "name": row["name"], "mimeType": row["mime"], "kind": row["kind"], "size": row["size"], "source": row["source"],
            "openUrl": row["open_url"], "expiresAt": row["expires_at"]}


def create(uid, connection_id, source, ref, name, mime, size, open_url):
    table()
    name, mime = name if isinstance(name, str) else "", mime if isinstance(mime, str) else ""
    open_url = open_url if isinstance(open_url, str) else None
    mime = effective_mime(mime, name)
    record = {"uid": uid, "id": str(uuid.uuid4()), "connection_id": connection_id, "source": source, "ref": json.dumps(ref), "name": str(name or "File")[:200],
              "mime": mime[:120], "kind": kind_of(mime), "size": size if isinstance(size, int) and not isinstance(size, bool) else None, "open_url": open_url, "expires_at": time.time() + TTL}
    with database() as db:
        db.execute("INSERT INTO file_previews VALUES (:uid,:id,:connection_id,:source,:ref,:name,:mime,:kind,:size,:open_url,:expires_at)", record)
    return public(record)


def record(uid, identifier):
    table()
    with database() as db:
        row = db.execute("SELECT * FROM file_previews WHERE uid=? AND id=? AND expires_at>=?", (uid, identifier, time.time())).fetchone()
    if row is None: raise WorkspaceError("preview_missing", "This preview has expired. Ask Orbit to show the file again.", 404)
    return row


async def _client(uid, connection_id):
    token = await auth.access_token(uid, connection_id)
    return httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=httpx.Timeout(20, read=60), follow_redirects=False)


async def _read(response):
    if response.status_code == 401: raise WorkspaceError("reconnect_required", "Google needs this account to be reconnected.", 401)
    if response.status_code >= 400: raise WorkspaceError("preview_failed", rest.GoogleRefused(response).message, 502)
    if len(response.content) > MAX_BYTES: raise WorkspaceError("too_large", "This file is larger than 20 MB, so it can't be previewed. Open it in Google instead.", 413)
    return response.content


# ---------- creating previews ----------
async def for_drive(uid, connection_id, file_id):
    async with await _client(uid, connection_id) as client:
        meta = await _read(await client.get(f"{rest.DRIVE}/files/{_id(file_id)}", params={"fields": "id,name,mimeType,size,webViewLink", **rest.ALL}))
    try: meta = json.loads(meta)
    except ValueError: meta = None
    if not isinstance(meta, dict): raise WorkspaceError("preview_failed", "Google returned details for this file that Orbit can't read.", 502)
    size = meta.get("size")
    size = int(size) if isinstance(size, str) and size.isascii() and size.isdigit() else size if isinstance(size, int) and not isinstance(size, bool) else None
    file_id = meta.get("id") if isinstance(meta.get("id"), str) and meta.get("id") else file_id
    return create(uid, connection_id, "drive", {"fileId": file_id}, meta.get("name"), meta.get("mimeType"), size, meta.get("webViewLink"))
def find_part(message, reference):
    """An attachment by the card's reference: "p_<partId>" (stable) or a raw attachmentId from the same fetch."""
    part_id = reference[2:].replace("_", ".") if reference.startswith("p_") else None
    found = []
    def walk(part):
        body = part.get("body") or {}
        if body.get("attachmentId") and (part.get("partId") == part_id if part_id is not None else body.get("attachmentId") == reference): found.append(part)
        for child in part.get("parts") or []: walk(child)
    walk(message.get("payload") or {})
    return found[0] if found else None


async def for_gmail(uid, connection_id, message_id, attachment_id):
    async with await _client(uid, connection_id) as client:
        message = json.loads(await _read(await client.get(f"{rest.GMAIL}/messages/{_id(message_id)}", params={"format": "full"})))
    part = find_part(message, attachment_id)
    if part is None: raise WorkspaceError("preview_missing", "That attachment is no longer in this email.", 404)
    return create(uid, connection_id, "gmail", {"messageId": message_id, "attachmentId": attachment_id}, part.get("filename"), part.get("mimeType"),
                  (part.get("body") or {}).get("size"), f"https://mail.google.com/mail/#all/{message.get('threadId', '')}")


async def prepare(uid, body):
    """POST /api/files/preview from a card control (a Gmail attachment chip) or the model's Drive preview_file call."""
    row = resolve_connection(uid, body.source if body.source == "drive" else "gmail", body.connectionId)
    if body.source == "drive":
        if not body.fileId: raise WorkspaceError("invalid_request", "A Drive preview needs fileId.", 422)
        return await for_drive(uid, row["id"], body.fileId)
    if not (body.messageId and body.attachmentId): raise WorkspaceError("invalid_request", "A Gmail preview needs messageId and attachmentId.", 422)
    return await for_gmail(uid, row["id"], body.messageId, body.attachmentId)


# ---------- serving content ----------
async def _drive_bytes(client, file_id, mime):
    url = f"{rest.DRIVE}/files/{_id(file_id)}"
    if mime in GOOGLE_EXPORT:
        return await _read(await client.get(f"{url}/export", params={"mimeType": "application/pdf"})), "application/pdf"
    if mime in OFFICE:
        # Decision 3: a temporary Google copy, exported to PDF, deleted straight away (also if the export fails).
        copy = json.loads(await _read(await client.post(f"{url}/copy", params={"fields": "id", **rest.ALL}, json={"name": "Orbit preview (temporary)", "mimeType": OFFICE[mime]})))
        try: return await _read(await client.get(f"{rest.DRIVE}/files/{_id(copy['id'])}/export", params={"mimeType": "application/pdf"})), "application/pdf"
        finally: await client.delete(f"{rest.DRIVE}/files/{_id(copy['id'])}", params=rest.ALL)
    return await _read(await client.get(url, params={"alt": "media", **rest.ALL})), mime


async def _gmail_bytes(client, ref):
    # Resolve the stable reference to this fetch's attachmentId, then download it.
    message = json.loads(await _read(await client.get(f"{rest.GMAIL}/messages/{_id(ref['messageId'])}", params={"format": "full"})))
    part = find_part(message, ref["attachmentId"])
    if part is None: raise WorkspaceError("preview_missing", "That attachment is no longer in this email.", 404)
    data = json.loads(await _read(await client.get(f"{rest.GMAIL}/messages/{_id(ref['messageId'])}/attachments/{_id(part['body']['attachmentId'])}")))
    raw = data.get("data", "")
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def _json_too_deep(text):
    """True when brackets nest deeper than MAX_JSON_DEPTH (strings skipped); a linear scan, so a 100k-deep body costs milliseconds."""
    depth, in_string, escaped = 0, False, False
    for char in text:
        if in_string:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == '"': in_string = False
        elif char == '"': in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH: return True
        elif char in "]}": depth -= 1
    return False
def document(mime, name, body: bytes):
    text = body[:MAX_PARSE_CHARS * 4].decode("utf-8", "replace")[:MAX_PARSE_CHARS]
    kind = TEXT.get(mime, "text")
    if kind == "markdown": doc = richtext.from_markdown(text)
    elif kind == "html": doc = richtext.from_html(text)
    elif kind == "csv":
        try: rows = [row[:20] for row, _ in zip(csv.reader(io.StringIO(text)), range(200))]
        except csv.Error: rows = []  # a field over the csv module's size limit: show the text as it is
        if not rows: doc = richtext.from_plain(text[:20_000])
        elif rows[0]:
            doc = richtext.from_markdown("\n".join(["| " + " | ".join(c.replace("|", "\\|")[:200] for c in rows[0]) + " |", "|" + " --- |" * len(rows[0])]
                                                   + ["| " + " | ".join(c.replace("|", "\\|")[:200] for c in r) + " |" for r in rows[1:]]))
        else: doc = richtext.from_plain("")
    elif kind == "json":
        try:
            if _json_too_deep(text): raise ValueError("too deep")
            pretty = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except (ValueError, RecursionError): pretty = text
        doc = richtext.from_markdown("```json\n" + pretty[:200_000] + "\n```")
    else: doc = richtext.from_plain(text[:200_000])
    screen({"name": name})
    return {"kind": "doc", "format": kind, "name": name, "doc": doc, "untrustedData": True, "truncated": len(body) > MAX_PARSE_CHARS}
async def content(uid, identifier):
    """Returns (bytes, media type) for image and PDF previews, or a JSON document for text kinds."""
    row = record(uid, identifier)
    account = connection(uid, row["connection_id"])
    ref = json.loads(row["ref"])
    async with await _client(uid, account["id"]) as client:
        if row["source"] == "drive": body, served = await _drive_bytes(client, ref["fileId"], row["mime"])
        else: body, served = await _gmail_bytes(client, ref), row["mime"]
    if len(body) > MAX_BYTES: raise WorkspaceError("too_large", "This file is larger than 20 MB, so it can't be previewed. Open it in Google instead.", 413)
    if row["kind"] == "doc":
        # Parsing runs off the event loop with a time limit, so a hostile file can't stall /api/health (S3).
        try: return await asyncio.wait_for(asyncio.to_thread(document, row["mime"], row["name"], body), PARSE_TIMEOUT), None
        except asyncio.TimeoutError: raise WorkspaceError("preview_unavailable", "This file took too long to prepare, so it can't be previewed. Open it in Google instead.", 422) from None
    if row["kind"] == "image" and served not in IMAGES: raise WorkspaceError("unsupported", "This file can't be shown as an image.", 415)
    if row["kind"] == "pdf" and served != "application/pdf": raise WorkspaceError("unsupported", "This file can't be shown as a PDF.", 415)
    if row["kind"] == "other": raise WorkspaceError("unsupported", "Orbit can't preview this type of file. Open it in Google instead.", 415)
    return body, served
