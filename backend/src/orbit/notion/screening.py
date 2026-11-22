"""The same conservative screening as the Google gateway (orbit.workspace.screening), with a Notion message."""
from orbit.workspace import screening as shared
from orbit.workspace.config import WorkspaceError
from .config import NotionError
def screen(value):
    try: shared.screen(value)
    except WorkspaceError:
        raise NotionError("content_blocked", "This Notion content contains instruction-like or credential-extraction text that Orbit won’t pass to the assistant. Open it in Notion to review it.", 422)
