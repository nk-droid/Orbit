"""Notion configuration (spec: .kiro/specs/notion-integration). Tokens are sealed with the integration token key that Google already uses."""
import json
import os
from urllib.parse import urlsplit
from cryptography.fernet import Fernet
from orbit.workspace.config import ROOT, WorkspaceError
TOOL = json.loads((ROOT / "shared/config/notion-tool.json").read_text())
POLICY = json.loads((ROOT / "shared/config/notion-tools.json").read_text())
INTENTS = json.loads((ROOT / "shared/config/notion-intents.json").read_text())
class NotionError(WorkspaceError):
    """Same {code, message} body as the Google errors, so clients share one error path."""
def endpoint():
    # Tests point this at an in-memory fake; production uses Notion's hosted server.
    return os.getenv("ORBIT_NOTION_MCP_URL", POLICY["endpoint"])
def resource(): return POLICY["resource"] if endpoint() == POLICY["endpoint"] else endpoint()
def redirect_uri():
    value = os.getenv("ORBIT_NOTION_REDIRECT_URI", POLICY["redirectDefault"])
    parsed = urlsplit(value)
    if (parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))) or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise NotionError("invalid_configuration", "The Notion connection callback needs a valid HTTPS or localhost URL.", 503)
    return value
def cipher():
    try: return Fernet(os.environ["ORBIT_GOOGLE_TOKEN_KEY"].encode())
    except (KeyError, ValueError, TypeError):
        raise NotionError("not_configured", "Secure connection storage hasn’t been configured on this Orbit server yet (ORBIT_GOOGLE_TOKEN_KEY).", 503)
def ready():
    if os.getenv("ORBIT_NOTION_DISABLED") == "1": return False
    try: cipher(); redirect_uri(); return True
    except NotionError: return False
def seal(value): return cipher().encrypt(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()).decode()
def unseal(value):
    try: return json.loads(cipher().decrypt(value.encode()))
    except NotionError: raise
    except Exception: raise NotionError("storage_unavailable", "Notion connection storage could not be opened. Check the server’s encryption key.", 503)
