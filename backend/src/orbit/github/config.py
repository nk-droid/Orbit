"""GitHub configuration (spec §6.2). Backend only: the GitHub App's client ID and secret, its slug and the callback.
Tokens are sealed with the integration token key that Google and Notion already use."""
import json
import os
from urllib.parse import urlsplit
from cryptography.fernet import Fernet
from orbit.workspace.config import ROOT, WorkspaceError
TOOL = json.loads((ROOT / "shared/config/github-tool.json").read_text())
POLICY = json.loads((ROOT / "shared/config/github-tools.json").read_text())
INTENTS = json.loads((ROOT / "shared/config/github-intents.json").read_text())
class GitHubError(WorkspaceError):
    """Same {code, message} body as the Google and Notion errors."""
def endpoint(): return os.getenv("ORBIT_GITHUB_MCP_URL", POLICY["endpoint"])
def api_base(): return os.getenv("ORBIT_GITHUB_API_URL", POLICY["apiBase"]).rstrip("/")
def web_base(): return os.getenv("ORBIT_GITHUB_WEB_URL", POLICY["webBase"]).rstrip("/")
def app():
    client_id, secret = os.getenv("ORBIT_GITHUB_APP_CLIENT_ID", "").strip(), os.getenv("ORBIT_GITHUB_APP_CLIENT_SECRET", "").strip()
    if not client_id or not secret: raise GitHubError("not_configured", "GitHub isn’t set up on this Orbit server yet. Add the GitHub App settings to connect accounts.", 503)
    redirect = os.getenv("ORBIT_GITHUB_REDIRECT_URI", POLICY["redirectDefault"])
    parsed = urlsplit(redirect)
    if (parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))) or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise GitHubError("invalid_configuration", "The GitHub connection callback needs a valid HTTPS or localhost URL.", 503)
    slug = os.getenv("ORBIT_GITHUB_APP_SLUG", "").strip()
    return {"client_id": client_id, "client_secret": secret, "redirect_uri": redirect, "slug": slug if slug.replace("-", "").isalnum() else ""}
def cipher():
    try: return Fernet(os.environ["ORBIT_GOOGLE_TOKEN_KEY"].encode())
    except (KeyError, ValueError, TypeError):
        raise GitHubError("not_configured", "Secure connection storage hasn’t been configured on this Orbit server yet (ORBIT_GOOGLE_TOKEN_KEY).", 503)
def ready():
    try: app(); cipher(); return True
    except GitHubError: return False
def install_url():
    try: slug = app()["slug"]
    except GitHubError: return None
    return f"{web_base()}/apps/{slug}/installations/new" if slug else None
def seal(value): return cipher().encrypt(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()).decode()
def unseal(value):
    try: return json.loads(cipher().decrypt(value.encode()))
    except GitHubError: raise
    except Exception: raise GitHubError("storage_unavailable", "GitHub connection storage could not be opened. Check the server’s encryption key.", 503)
