#!/usr/bin/env python3
"""Reference model for the Orbit card deck (spec: .kiro/specs/card-controls/design.md §6).

Writes shared/fixtures/card-deck.json, which web (card-deck.ts), Android (CardDeck.kt)
and macOS (CardDeck.swift) replay. Change the rules here first, regenerate, then make
every platform pass:  python3 scripts/generate-card-deck-fixture.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = json.loads((ROOT / "shared/config/card-tool.json").read_text())["manageCards"]
HARD = SETTINGS["hardMax"]
ATTENTION = SETTINGS["attention"]


def needs_attention(kind, status=None, submitted=False):
    rule = ATTENTION.get(kind)
    if rule is None:
        return False
    if rule == "unsubmitted":
        return not submitted
    if rule == "unsaved":
        return status != "saved"
    return status in rule


class Deck:
    def __init__(self):
        self.items, self.maximized, self.suppressed, self.undo_entry = [], None, set(), None

    def index(self, id_):
        return next((i for i, c in enumerate(self.items) if c["id"] == id_), -1)

    def add(self, card, explicit=False):
        at = self.index(card["id"])
        if at >= 0:
            self.items[at] = {**card, "minimized": self.items[at]["minimized"]}
            if explicit:
                self.restore(card["id"])
            return {"result": "updated"}
        if card["id"] in self.suppressed and not explicit:
            return {"result": "suppressed"}
        if len(self.items) >= HARD and not card["trusted"]:
            return {"result": "full"}
        self.suppressed.discard(card["id"])
        self.undo_entry = None  # a new card changes positions, so an older close can't be undone
        self.items.append({**card, "minimized": False})
        # No card is ever closed automatically: older cards stay on the stage behind newer ones until the user closes them.
        return {"result": "added"}

    def minimize(self, id_):
        at = self.index(id_)
        if at < 0:
            return {"result": "not_found"}
        self.items[at]["minimized"] = True
        if self.maximized == id_:
            self.maximized = None
        return {"result": "ok"}

    def restore(self, id_):
        at = self.index(id_)
        if at < 0:
            return {"result": "not_found"}
        card = self.items.pop(at)
        card["minimized"] = False
        self.items.append(card)
        return {"result": "ok"}

    def maximize(self, id_):
        at = self.index(id_)
        if at < 0:
            return {"result": "not_found"}
        self.items[at]["minimized"] = False
        self.maximized = id_
        return {"result": "ok"}

    def unmaximize(self):
        self.maximized = None
        return {"result": "ok"}

    def _remove(self, ids, by):
        entries, was_maximized = [], self.maximized if self.maximized in ids else None
        for id_ in ids:
            at = self.index(id_)
            entries.append({"card": dict(self.items[at]), "index": at})
        for entry in entries:
            self.items.remove(next(c for c in self.items if c["id"] == entry["card"]["id"]))
            if entry["card"]["trusted"]:
                self.suppressed.add(entry["card"]["id"])
            if self.maximized == entry["card"]["id"]:
                self.maximized = None
        if entries:
            self.undo_entry = {"by": by, "entries": entries, "maximized": was_maximized}

    def close(self, id_, by):
        at = self.index(id_)
        if at < 0:
            return {"result": "not_found"}
        if by == "model" and self.items[at]["attention"]:
            return {"result": "needs_user"}
        self._remove([id_], by)
        return {"result": "closed"}

    def close_all(self, by):
        ids = [c["id"] for c in self.items if not c["attention"]]
        self._remove(ids, by)
        return {"result": "ok", "closed": len(ids), "remaining": len(self.items)}

    def minimize_all(self):
        for card in self.items:
            card["minimized"] = True
        self.maximized = None
        return {"result": "ok"}

    def restore_all(self):
        for card in self.items:
            card["minimized"] = False
        return {"result": "ok"}

    def undo(self, by):
        entry = self.undo_entry
        if entry is None or (by == "model" and entry["by"] != "model"):
            return {"result": "nothing"}
        for item in sorted(entry["entries"], key=lambda e: e["index"]):
            card = item["card"]
            if self.index(card["id"]) >= 0:
                continue
            self.suppressed.discard(card["id"])
            self.items.insert(min(item["index"], len(self.items)), dict(card))
        if entry["maximized"] and self.maximized is None and self.index(entry["maximized"]) >= 0:
            self.maximized = entry["maximized"]
        self.undo_entry = None
        return {"result": "restored"}

    def expire_undo(self):
        self.undo_entry = None
        return {"result": "ok"}

    def state(self):
        return {"cards": [{"id": c["id"], "minimized": c["minimized"], "attention": c["attention"]} for c in self.items],
                "maximized": self.maximized, "suppressed": sorted(self.suppressed),
                "undo": None if self.undo_entry is None else {"by": self.undo_entry["by"], "ids": [e["card"]["id"] for e in self.undo_entry["entries"]]}}

    def apply(self, step):
        op = step["op"]
        if op == "add":
            return self.add(step["card"], step.get("explicit", False))
        if op in ("minimize", "restore", "maximize"):
            return getattr(self, op)(step["id"])
        if op == "close":
            return self.close(step["id"], step["by"])
        if op == "closeAll":
            return self.close_all(step["by"])
        if op == "undo":
            return self.undo(step["by"])
        return {"unmaximize": self.unmaximize, "minimizeAll": self.minimize_all, "restoreAll": self.restore_all, "expireUndo": self.expire_undo}[op]()


def card(id_, kind="note", attention=False, trusted=False):
    return {"id": id_, "kind": kind, "title": id_.title(), "attention": attention, "trusted": trusted}


def add(id_, explicit=False, **kw):
    return {"op": "add", "card": card(id_, **kw), "explicit": explicit}


def notes(n, prefix="n"):
    return [add(f"{prefix}{i}") for i in range(1, n + 1)]


SEQUENCES = {
    "minimize and restore keep the card and move it to the top": [add("a"), add("b"), {"op": "minimize", "id": "a"}, {"op": "restore", "id": "a"}],
    "maximize then minimize clears the maximized card": [add("a"), add("b"), {"op": "maximize", "id": "a"}, {"op": "minimize", "id": "a"}],
    "maximizing a minimized card brings it back": [add("a"), {"op": "minimize", "id": "a"}, {"op": "maximize", "id": "a"}],
    "only one card is maximized": [add("a"), add("b"), {"op": "maximize", "id": "a"}, {"op": "maximize", "id": "b"}, {"op": "unmaximize"}],
    "close then undo restores position and view": [add("a"), add("b"), add("c"), {"op": "minimize", "id": "b"}, {"op": "close", "id": "b", "by": "user"}, {"op": "undo", "by": "user"}],
    "closing the maximized card clears maximize": [add("a"), {"op": "maximize", "id": "a"}, {"op": "close", "id": "a", "by": "user"}],
    "undo brings back a maximized card maximized": [add("a"), add("b"), {"op": "maximize", "id": "a"}, {"op": "close", "id": "a", "by": "user"}, {"op": "undo", "by": "user"}],
    "undo expires": [add("a"), {"op": "close", "id": "a", "by": "user"}, {"op": "expireUndo"}, {"op": "undo", "by": "user"}],
    "only the latest close can be undone": [add("a"), add("b"), {"op": "close", "id": "a", "by": "user"}, {"op": "close", "id": "b", "by": "user"}, {"op": "undo", "by": "user"}],
    "a new card cancels undo": [add("a"), {"op": "close", "id": "a", "by": "user"}, add("b"), {"op": "undo", "by": "user"}],
    "closed trusted cards stay suppressed from background refreshes": [add("r", kind="reminder", trusted=True), {"op": "close", "id": "r", "by": "user"}, add("r", kind="reminder", trusted=True)],
    "an explicit request shows a closed trusted card again": [add("r", kind="reminder", trusted=True), {"op": "close", "id": "r", "by": "user"}, add("r", explicit=True, kind="reminder", trusted=True)],
    "a background update keeps view and position": [add("w", kind="workspace", trusted=True, attention=True), add("a"), {"op": "minimize", "id": "w"}, add("w", kind="workspace", trusted=True, attention=False)],
    "an explicit update restores and moves to the top": [add("w", kind="workspace", trusted=True), add("a"), {"op": "minimize", "id": "w"}, add("w", explicit=True, kind="workspace", trusted=True)],
    "undo of a re-projected card is skipped": [add("w", kind="workspace", trusted=True), add("a"), {"op": "close", "id": "w", "by": "user"}, add("w", explicit=True, kind="workspace", trusted=True), {"op": "undo", "by": "user"}],
    "a new card never closes an older one": [add("g", kind="workspace", trusted=True, attention=True)] + notes(12),
    "the maximized card and every other card stay when more open": notes(8) + [{"op": "maximize", "id": "n1"}, add("x")],
    "cards that need the user are kept": [add(f"g{i}", kind="workspace", trusted=True, attention=True) for i in range(1, 10)],
    "at the hard cap generated cards are refused and nothing is closed": notes(16) + [add("x"), add("r", kind="reminder", trusted=True)],
    "the hard cap refuses generated cards but not trusted ones": [add(f"g{i}", kind="workspace", trusted=True, attention=True) for i in range(1, 17)] + [add("note"), add("t", kind="workspace", trusted=True, attention=True)],
    "close all keeps cards that need the user, and undo brings the rest back": [add("a"), add("g", kind="workspace", trusted=True, attention=True), add("b"), {"op": "closeAll", "by": "user"}, {"op": "undo", "by": "user"}],
    "the model can't close a card that needs the user": [add("g", kind="workflow_run", trusted=True, attention=True), {"op": "close", "id": "g", "by": "model"}, {"op": "close", "id": "g", "by": "user"}],
    "the model can minimize a card that needs the user": [add("g", kind="workspace", trusted=True, attention=True), {"op": "minimize", "id": "g"}],
    "the model can't undo the user's close": [add("a"), {"op": "close", "id": "a", "by": "user"}, {"op": "undo", "by": "model"}, {"op": "undo", "by": "user"}],
    "the user can undo the model's close": [add("a"), {"op": "close", "id": "a", "by": "model"}, {"op": "undo", "by": "user"}],
    "the model can undo its own close": [add("a"), add("b"), {"op": "closeAll", "by": "model"}, {"op": "undo", "by": "model"}],
    "minimize all and restore all keep order": [add("a"), add("b"), add("c"), {"op": "maximize", "id": "b"}, {"op": "minimizeAll"}, {"op": "restoreAll"}],
    "unknown ids are reported": [add("a"), {"op": "minimize", "id": "zz"}, {"op": "close", "id": "zz", "by": "user"}, {"op": "maximize", "id": "zz"}, {"op": "restore", "id": "zz"}],
    "close all with nothing to close leaves no undo": [add("g", kind="workspace", trusted=True, attention=True), {"op": "closeAll", "by": "user"}, {"op": "undo", "by": "user"}],
}

ATTENTION_VECTORS = [
    {"kind": "workspace", "status": "pending", "expect": True}, {"kind": "workspace", "status": "confirmation_required", "expect": True},
    {"kind": "workspace", "status": "succeeded", "expect": False}, {"kind": "browser_session", "status": "pending", "expect": True},
    {"kind": "browser_session", "status": "ready", "expect": False}, {"kind": "workflow_draft", "status": "ready", "expect": True},
    {"kind": "workflow_draft", "status": "needs_review", "expect": True}, {"kind": "workflow_draft", "status": "saved", "expect": False},
    {"kind": "workflow_run", "status": "waiting_user", "expect": True}, {"kind": "workflow_run", "status": "waiting_approval", "expect": True},
    {"kind": "workflow_run", "status": "paused", "expect": True}, {"kind": "workflow_run", "status": "waiting_assistant", "expect": False},
    {"kind": "workflow_run", "status": "completed", "expect": False}, {"kind": "result", "status": "conflict", "expect": True},
    {"kind": "result", "status": "error", "expect": False}, {"kind": "browser", "submitted": False, "expect": True},
    {"kind": "browser", "submitted": True, "expect": False}, {"kind": "note", "expect": False}, {"kind": "checklist", "expect": False},
    {"kind": "chart", "expect": False}, {"kind": "reminder", "status": "pending", "expect": False}, {"kind": "workflows", "status": "ready", "expect": False},
    {"kind": "task", "status": "awaiting_approval", "expect": True}, {"kind": "task", "status": "needs_attention", "expect": True},
    {"kind": "task", "status": "in_progress", "expect": False}, {"kind": "task", "status": "completed", "expect": False},
    {"kind": "notion_review", "status": "pending", "expect": True}, {"kind": "notion_review", "status": "unknown", "expect": True},
    {"kind": "notion_review", "status": "succeeded", "expect": False}, {"kind": "notion_page", "status": "succeeded", "expect": False},
    {"kind": "github_review", "status": "pending", "expect": True}, {"kind": "github_review", "status": "unknown", "expect": True},
    {"kind": "github_review", "status": "succeeded", "expect": False}, {"kind": "github_item", "status": "succeeded", "expect": False},
]


def main():
    sequences = []
    for name, steps in SEQUENCES.items():
        deck, out = Deck(), []
        for step in steps:
            out.append({**step, "expect": deck.apply(step), "state": deck.state()})
        sequences.append({"name": name, "steps": out})
    for vector in ATTENTION_VECTORS:
        assert needs_attention(vector["kind"], vector.get("status"), vector.get("submitted", False)) == vector["expect"], vector
    fixture = {"description": "Generated by scripts/generate-card-deck-fixture.py (reference model for .kiro/specs/card-controls). Do not edit by hand.",
               "hardMax": HARD, "attention": ATTENTION_VECTORS, "sequences": sequences}
    (ROOT / "shared/fixtures/card-deck.json").write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(sequences)} sequences and {len(ATTENTION_VECTORS)} attention vectors")


if __name__ == "__main__":
    main()
