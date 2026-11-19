import hashlib
import json
import os
import re
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from jsonschema import Draft202012Validator

BACKEND = Path(__file__).resolve().parents[3]
ROOT = BACKEND.parent
SETTINGS = json.loads((ROOT / "shared/config/workflows.json").read_text())
SCHEMA = json.loads((ROOT / "shared/schemas/workflow.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
LIMITS = SETTINGS["limits"]
CONSEQUENTIAL = re.compile(SETTINGS["consequentialPattern"], re.I)
PERSONAL = re.compile(SETTINGS["personalPattern"], re.I)
TERMINAL = ("completed", "failed", "cancelled")
WAITING = ("waiting_assistant", "waiting_device", "waiting_user", "waiting_approval")


class WorkflowError(HTTPException):
    def __init__(self, code, message, status=400, **extra):
        super().__init__(status_code=status, detail={"code": code, "message": message, **extra})


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80]
    return slug or "workflow"


def cipher():
    """ORBIT_DATA_KEY, falling back to the existing Google token key (decision D6)."""
    key = os.getenv("ORBIT_DATA_KEY") or os.getenv("ORBIT_GOOGLE_TOKEN_KEY")
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        return None


def seal(value):
    box = cipher()
    return box.encrypt(canonical(value).encode()).decode() if box else None


def unseal(value):
    box = cipher()
    if not box or not value:
        return None
    try:
        return json.loads(box.decrypt(value.encode()))
    except (InvalidToken, ValueError):
        return None


def documents_root():
    path = Path(os.getenv("ORBIT_DOCUMENTS_DIR", BACKEND / ".data/documents"))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path
