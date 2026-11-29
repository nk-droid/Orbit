# File previews

Orbit shows files from Google Drive and Gmail attachments on cards, on web, Android, macOS and iOS.

## What shows how

| File | On the card |
| --- | --- |
| Images (PNG, JPEG, GIF, WebP) | The image, scaled to the card |
| PDF | The PDF, scrollable inside the card (PDFKit on macOS/iOS, `PdfRenderer` on Android, the browser's viewer on web) |
| Google Docs, Sheets, Slides | Exported by Google to PDF, shown as a PDF |
| Word, PowerPoint, Excel in Drive | Copied as a temporary Google file, exported to PDF and the copy deleted straight away |
| Markdown, HTML, plain text, CSV, JSON | The rich-text renderer: Markdown formatted, HTML without scripts or styles, CSV as a table, JSON as code. Remote images stay unloaded, as in mail |
| SVG and anything else | The file's details and an Open link (SVG can carry scripts, so it is never drawn) |

Every preview has **Open in Google Drive** or **Open in Gmail**. Files over 20 MB show their details only.

## How you get one

- **Drive:** ask, for example "show me my resume PDF". The assistant finds the file and calls `preview_file`.
- **Gmail:** open an email; each attachment has a **Preview** button. The user's Preview action opens it, by tap or unambiguous named-control command. The model cannot open an attachment preview itself.

## Privacy

Preview content stays in the card. The assistant gets a file's name, type and size, never its bytes or text; it can read a Drive file's text only with `read_file` when you ask. The backend downloads with the account's own Google token for each view, so no Google token reaches a device, and nothing is stored: a preview ID expires after 30 minutes and binds one file of one of your accounts. Android writes a PDF to its cache only while it is on screen.

## API

- `POST /api/files/preview` with `{source: "drive", connectionId, fileId}` or `{source: "gmail", connectionId, messageId, attachmentId}`. Gmail's `attachmentId` on a card is a stable part reference (`p_<partId>`), because Gmail issues new attachment IDs on every fetch.
- `GET /api/files/preview/{id}`: image or PDF bytes (`nosniff`, a sandboxing CSP, `no-store`), or for text kinds a rich-text document marked untrusted.
- A Drive `preview_file` result carries `result.view = {kind: "file", title, preview: {...}}`; clients drop the view from what the model receives.

Code: `backend/src/orbit/workspace/files.py`, `FilePreview.tsx` (web), `FilePreviewUi.kt` (Android), `FilePreviewView.swift` (macOS/iOS). Contract: `shared/fixtures/file-preview-contract.json`, written by `ORBIT_UPDATE_FIXTURES=1 pytest tests/test_file_previews.py` and replayed by `test:file-preview`, `FilePreviewContractTest.kt` and `check-google.swift`.

## Verified

25 Nov 2026 in the iOS Simulator with a real account: a Drive PDF from `preview_file`, and a Gmail PDF attachment from its Preview button. Web and Android are covered by their contract replays only.
