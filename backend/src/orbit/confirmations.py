"""Spoken and typed confirmations (docs/features/confirmations.md). Shared by every approval route.
`via` records how the user said yes or no: the card button, or their own spoken or typed answer. It never relaxes a digest or binding check.
The prompts are the sentences the assistant asks aloud; they come from shared/config/confirmations.json."""
import json
from pathlib import Path
from typing import Literal
from fastapi import HTTPException
CONFIG = json.loads((Path(__file__).resolve().parents[3] / "shared/config/confirmations.json").read_text())
PROMPTS = CONFIG["prompts"]
Via = Literal["card", "voice", "typed"]
SOURCES = ("card", "voice", "typed")
def check_via(via):
    if via not in SOURCES:
        raise HTTPException(422, {"code": "invalid_approval", "message": "Decide on the card, or answer yes or no to Orbit's question."})
    return via
def prompt(key, **values):
    """The named prompt with {placeholders} filled. Values are flattened to one line and clipped; they are display text only."""
    text = PROMPTS[key]
    for key, value in values.items():
        text = text.replace("{" + key + "}", " ".join(str(value).split())[:200])
    return text
def sentence(text):
    """A summary ready to precede a question: one line, ends with a full stop."""
    text = " ".join(str(text or "").split())
    return text if not text or text[-1] in ".!?" else text + "."
