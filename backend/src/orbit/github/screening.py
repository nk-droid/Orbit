"""The same conservative screening as the Google gateway (orbit.workspace.screening), with a GitHub message."""
from orbit.workspace import screening as shared
from orbit.workspace.config import WorkspaceError
from .config import GitHubError
def screen(value):
    try: shared.screen(value)
    except WorkspaceError:
        raise GitHubError("content_blocked", "This GitHub content contains instruction-like or credential-extraction text that Orbit won’t pass to the assistant. Open it on GitHub to review it.", 422)
