"""Google Maps (Maps Experience agent tools, formerly Grounding Lite) through the backend's MCP client."""
import json
from pathlib import Path
from fastapi import HTTPException
ROOT = Path(__file__).resolve().parents[4]
CONFIG = json.loads((ROOT / "shared/config/maps.json").read_text())
LIMITS = CONFIG["limits"]
class MapsError(HTTPException):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(status_code=status, detail={"code": code, "message": message})
