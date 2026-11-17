import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from cryptography.fernet import Fernet
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[3]
ROOT = BACKEND.parent
SERVICES = json.loads((ROOT / "shared/config/google-workspace.json").read_text())
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"

class WorkspaceError(HTTPException):
    def __init__(self, code, message, status=400):
        super().__init__(status_code=status, detail={"code": code, "message": message})

def client_config():
    path = Path(os.getenv("ORBIT_GOOGLE_OAUTH_CLIENT_FILE", ".secrets/google-oauth-client.json"))
    if not path.is_absolute(): path = BACKEND / path
    try:
        value = json.loads(path.read_text())["web"]
        if not isinstance(value["client_id"], str) or not value["client_id"].endswith(".apps.googleusercontent.com"): raise ValueError("Invalid client ID")
        if not isinstance(value["client_secret"], str) or not value["client_secret"]: raise ValueError("Missing client secret")
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        raise WorkspaceError("not_configured", "Google services aren’t set up for this Orbit installation yet.", 503)
    redirect = os.getenv("ORBIT_GOOGLE_REDIRECT_URI", "http://localhost:8000/api/google/oauth/callback")
    parsed = urlsplit(redirect)
    if (parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"))) or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise WorkspaceError("invalid_configuration", "The Google connection callback needs a valid HTTPS or localhost URL.", 503)
    return {"client_id": value["client_id"], "client_secret": value["client_secret"], "redirect_uri": redirect}

def cipher():
    try: return Fernet(os.environ["ORBIT_GOOGLE_TOKEN_KEY"].encode())
    except (KeyError, ValueError, TypeError):
        raise WorkspaceError("not_configured", "Secure Google connection storage hasn’t been configured yet.", 503)

def ready():
    try: client_config(); cipher(); return True
    except WorkspaceError: return False

def seal(value): return cipher().encrypt(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()).decode()
def unseal(value):
    try: return json.loads(cipher().decrypt(value.encode()))
    except WorkspaceError: raise
    except Exception: raise WorkspaceError("storage_unavailable", "Google connection storage could not be opened. Check the server’s encryption key.", 503)
