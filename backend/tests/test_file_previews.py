"""File previews (orbit/workspace/files.py) against a fake Google HTTP API: kinds, Office conversion and cleanup, Gmail
attachments, limits and ownership. Writes shared/fixtures/file-preview-contract.json with ORBIT_UPDATE_FIXTURES=1."""
import base64
import json
import os
import time
from pathlib import Path
from uuid import uuid4
import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from orbit.accounts import Account, current_account
from orbit.main import app
from orbit.workspace import files
from orbit.workspace.config import SERVICES, seal
from orbit.workspace.store import database

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "shared/fixtures/file-preview-contract.json"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
FILES = {
    "img1": {"id": "img1", "name": "photo.png", "mimeType": "image/png", "size": str(len(PNG)), "webViewLink": "https://drive.google.com/file/d/img1/view"},
    "doc1": {"id": "doc1", "name": "Plan", "mimeType": "application/vnd.google-apps.document", "webViewLink": "https://docs.google.com/document/d/doc1/edit"},
    "word1": {"id": "word1", "name": "Report.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "size": "2048", "webViewLink": "https://docs.google.com/document/d/word1/edit"},
    "md1": {"id": "md1", "name": "README.md", "mimeType": "text/markdown", "size": "40", "webViewLink": "https://drive.google.com/file/d/md1/view"},
    "svg1": {"id": "svg1", "name": "logo.svg", "mimeType": "image/svg+xml", "size": "90", "webViewLink": "https://drive.google.com/file/d/svg1/view"},
    "big1": {"id": "big1", "name": "huge.pdf", "mimeType": "application/pdf", "size": str(30 * 1024 * 1024), "webViewLink": "https://drive.google.com/file/d/big1/view"},
}
PARTS = [("0", None, "text/plain", b"Hi"),
         ("1", "notes.html", "text/html", b"<h1>Notes</h1><script>alert(1)</script><p>Hello <img src='https://evil.example/x.png'></p>"),
         ("2", "scan.pdf", "application/octet-stream", PDF)]


class FakeGoogle:
    def __init__(self): self.requests, self.deleted, self.fetches = [], [], 0
    def handler(self, request: httpx.Request):
        self.requests.append((request.method, request.url.path, dict(request.url.params)))
        path = request.url.path
        if path.startswith("/drive/v3/files/"):
            parts = path.split("/"); file_id = parts[4]
            if request.method == "DELETE": self.deleted.append(file_id); return httpx.Response(204)
            if len(parts) > 5 and parts[5] == "copy": return httpx.Response(200, json={"id": "copy-" + file_id})
            if len(parts) > 5 and parts[5] == "export": return httpx.Response(200, content=PDF, headers={"Content-Type": "application/pdf"})
            if request.url.params.get("alt") == "media":
                if file_id == "img1": return httpx.Response(200, content=PNG)
                if file_id == "md1": return httpx.Response(200, content=b"# Title\n\nSome **bold** text.")
                if file_id == "big1": return httpx.Response(200, content=b"0" * (21 * 1024 * 1024))
                return httpx.Response(200, content=b"<svg onload='x'></svg>")
            meta = FILES.get(file_id)
            return httpx.Response(200, json=meta) if meta else httpx.Response(404, json={"error": {"message": "File not found"}})
        if path == "/gmail/v1/users/me/messages/m1":
            # Like Gmail: every fetch issues new attachment IDs for the same parts.
            self.fetches += 1
            parts = [{"partId": pid, "mimeType": mime, "body": {"data": base64.urlsafe_b64encode(data).decode()}} if name is None else
                     {"partId": pid, "filename": name, "mimeType": mime, "body": {"attachmentId": f"att{pid}-{self.fetches}", "size": len(data)}} for pid, name, mime, data in PARTS]
            return httpx.Response(200, json={"id": "m1", "threadId": "t1", "payload": {"parts": parts}})
        if path.startswith("/gmail/v1/users/me/messages/m1/attachments/"):
            pid, fetch = path.rsplit("/", 1)[1][3:].split("-")
            if int(fetch) != self.fetches: return httpx.Response(400, json={"error": {"message": "Invalid attachment token"}})
            data = next(d for p_, n, m, d in PARTS if p_ == pid)
            return httpx.Response(200, json={"data": base64.urlsafe_b64encode(data).decode().rstrip("=")})
        return httpx.Response(404, json={"error": {"message": "Not found"}})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    client_file = tmp_path / "client.json"; client_file.write_text(json.dumps({"web": {"client_id": "fake.apps.googleusercontent.com", "client_secret": "fake"}}))
    monkeypatch.setenv("ORBIT_GOOGLE_OAUTH_CLIENT_FILE", str(client_file)); monkeypatch.setenv("ORBIT_GOOGLE_TOKEN_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ORBIT_DB_PATH", str(tmp_path / "orbit.sqlite3"))
    owner = {"uid": "alice"}
    app.dependency_overrides[current_account] = lambda: Account(uid=owner["uid"], email="orbit@example.invalid", emailVerified=True)
    cid = str(uuid4())
    with database() as db:
        db.execute("INSERT INTO google_connections VALUES (?,?,?,?,?,?,?,?,?,'connected',?,?)", ("alice", cid, "g-1", "me@example.invalid", "Work", json.dumps([]), json.dumps(list(SERVICES)),
                   seal({"access_token": "access-secret", "refresh_token": "refresh-secret", "expires_at": time.time() + 3600}), 1, time.time(), time.time()))
    fake = FakeGoogle()
    real = httpx.AsyncClient
    monkeypatch.setattr(files.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(fake.handler), **kw))
    async def token(uid, identifier): return "access-secret"
    monkeypatch.setattr(files.auth, "access_token", token)
    with TestClient(app) as client: yield client, owner, cid, fake
    app.dependency_overrides.clear()


def preview(client, cid, **body): return client.post("/api/files/preview", json={"connectionId": cid, **body})


def test_file_preview_contract_and_kinds(setup):
    client, owner, cid, fake = setup
    steps = []
    def step(name, response, binary=False):
        body = {"bytes": len(response.content), "contentType": response.headers.get("content-type", "").split(";")[0]} if binary else response.json()
        if isinstance(body, dict) and isinstance(body.get("preview"), dict): body["preview"] = {**body["preview"], "previewId": "preview-" + name.split()[0], "expiresAt": 0}
        steps.append({"name": name, "status": response.status_code, "response": body, **({"headers": {k: response.headers[k] for k in ("cache-control", "x-content-type-options", "content-security-policy")}} if binary else {})})
        return response

    image = step("image preview", preview(client, cid, source="drive", fileId="img1")).json()["preview"]
    assert image["kind"] == "image" and image["name"] == "photo.png" and image["openUrl"].startswith("https://drive.google.com/")
    got = step("image content", client.get(f"/api/files/preview/{image['previewId']}"), binary=True)
    assert got.content == PNG and got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff" and "sandbox" in got.headers["content-security-policy"]

    doc = step("google doc preview", preview(client, cid, source="drive", fileId="doc1")).json()["preview"]
    assert doc["kind"] == "pdf"
    got = step("google doc content", client.get(f"/api/files/preview/{doc['previewId']}"), binary=True)
    assert got.content == PDF and got.headers["content-type"] == "application/pdf"

    word = step("office preview", preview(client, cid, source="drive", fileId="word1")).json()["preview"]
    assert word["kind"] == "pdf"
    got = step("office content", client.get(f"/api/files/preview/{word['previewId']}"), binary=True)
    assert got.content == PDF and fake.deleted == ["copy-word1"], "the temporary Google copy is deleted right after the export"

    md = step("markdown preview", preview(client, cid, source="drive", fileId="md1")).json()["preview"]
    assert md["kind"] == "doc"
    body = step("markdown content", client.get(f"/api/files/preview/{md['previewId']}")).json()
    assert body["kind"] == "doc" and body["format"] == "markdown" and body["untrustedData"] and "Title" in json.dumps(body["doc"])

    svg = step("svg preview", preview(client, cid, source="drive", fileId="svg1")).json()["preview"]
    assert svg["kind"] == "other", "SVG can carry scripts, so it is never shown as an image"
    assert step("svg content refused", client.get(f"/api/files/preview/{svg['previewId']}")).status_code == 415

    big = preview(client, cid, source="drive", fileId="big1").json()["preview"]
    assert step("too large", client.get(f"/api/files/preview/{big['previewId']}")).status_code == 413

    html = step("gmail html preview", preview(client, cid, source="gmail", messageId="m1", attachmentId="p_1")).json()["preview"]
    assert html["kind"] == "doc" and html["openUrl"] == "https://mail.google.com/mail/#all/t1"
    rendered = json.dumps(step("gmail html content", client.get(f"/api/files/preview/{html['previewId']}")).json())
    assert "Notes" in rendered and "alert(1)" not in rendered and "<script" not in rendered
    assert '"title": "Image not loaded"' in rendered, "remote images in HTML stay unloaded references, as in mail cards"
    scan = step("gmail octet-stream pdf", preview(client, cid, source="gmail", messageId="m1", attachmentId="p_2")).json()["preview"]
    assert scan["kind"] == "pdf" and scan["mimeType"] == "application/pdf", "a .pdf attachment sent as octet-stream is still a PDF"
    got = step("gmail pdf content after a new fetch", client.get(f"/api/files/preview/{scan['previewId']}"), binary=True)
    assert got.content == PDF, "the stable part reference survives Gmail issuing new attachment IDs"
    assert step("missing attachment", preview(client, cid, source="gmail", messageId="m1", attachmentId="p_9")).status_code == 404

    owner["uid"] = "bob"
    assert step("other user's preview", client.get(f"/api/files/preview/{image['previewId']}")).status_code == 404
    owner["uid"] = "alice"
    assert step("invalid file id", preview(client, cid, source="drive", fileId="../etc")).status_code == 422

    value = {"description": "Recorded from the real /api/files/preview routes against a fake Google API. Clients replay the preview records and errors.", "steps": steps}
    if os.getenv("ORBIT_UPDATE_FIXTURES"): FIXTURE.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(FIXTURE.read_text()) == value, "The responses changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."


def test_preview_file_tool_gives_the_model_details_only():
    from orbit.workspace import rest, views
    tool = next(t for t in rest.DRIVE_TOOLS if t.name == "preview_file")
    assert tool.read and "never its content" in tool.description
    assert files.kind_of("image/svg+xml") == "other" and files.kind_of("application/vnd.ms-excel") == "pdf" and files.effective_mime("application/octet-stream", "a.MD") == "text/markdown"


def test_preview_file_view_keeps_its_kind_and_nests_the_record(setup):
    """Seen live on 25 Nov 2026: spreading the record over the view replaced kind "file" with "pdf", so no client showed it."""
    from orbit.workspace import views
    client, owner, cid, fake = setup
    view = views.build("alice", cid, "drive", "preview_file", {"fileId": "img1", "name": "photo.png", "mimeType": "image/png", "size": 70, "url": "https://drive.google.com/file/d/img1/view"})
    assert view["kind"] == "file" and view["title"] == "photo.png"
    assert view["preview"]["kind"] == "image" and view["preview"]["previewId"] and view["preview"]["openUrl"] == "https://drive.google.com/file/d/img1/view"
