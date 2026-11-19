import hashlib
import json
import os
import re
from pathlib import Path
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[3]
ROOT = BACKEND.parent
SETTINGS = json.loads((ROOT / "shared/config/browser-automation.json").read_text())
CONTRACT = json.loads((ROOT / "shared/fixtures/playwright-mcp-tools.json").read_text())
LIMITS = SETTINGS["limits"]
SENSITIVE = re.compile(SETTINGS["sensitivePattern"], re.I)


class BrowserError(HTTPException):
    def __init__(self, code, message, status=400):
        super().__init__(status_code=status, detail={"code": code, "message": message})


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def schema_hashes(tools):
    """Hash each recorded or discovered input schema the gateway depends on."""
    return {name: digest(schema) for name, schema in tools.items()}


def session_root():
    path = Path(os.getenv("ORBIT_BROWSER_DIR", BACKEND / ".data/browser-sessions"))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def test_allow():
    """One exact host:port for local fixture sites, only when ORBIT_ENV=test."""
    value = os.getenv("ORBIT_BROWSER_TEST_ALLOW")
    if not value:
        return None
    if os.getenv("ORBIT_ENV") != "test":
        raise RuntimeError("ORBIT_BROWSER_TEST_ALLOW is only permitted when ORBIT_ENV=test.")
    host, _, port = value.rpartition(":")
    return host.lower(), int(port)
