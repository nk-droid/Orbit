#!/usr/bin/env python3
"""Reference model for the Orbit card stage layout (spec: .kiro/specs/card-layout/design.md).

Writes shared/fixtures/card-layout.json, which web (card-layout.ts), Android (CardLayout.kt)
and macOS (CardLayout.swift) replay. Change the rules here first, regenerate, then make
every platform pass:  python3 scripts/generate-card-layout-fixture.py
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
C = json.loads((ROOT / "shared/config/card-layout.json").read_text())


def rnd(value):
    return int(math.floor(value + 0.5))


def clamp(low, value, high):
    return max(low, min(high, value))


def orb_size(h):
    return clamp(C["orb"]["min"], C["orb"]["fraction"] * h, C["orb"]["max"])


def fits(w, h, class_name):
    d = orb_size(h)
    if class_name == "L2" and w < C["orb"]["narrowLWidth"]:
        d = min(d, C["orb"]["narrowL"])
    need = d + 2 * C["zone"]["side"] + 2 * (C["card"]["minWidth"][class_name] + C["card"]["gap"] + C["card"]["margin"])
    return w >= need


def classify(w, h):
    k = C["classes"]
    if h < k["shortHeight"] and fits(w, h, "L1"):
        return "L1"
    if w < k["mWidth"]:
        return "S"
    if w < k["lWidth"]:
        return "M"
    return "XL3" if w >= k["xlWidth"] and h >= k["xlHeight"] else "L2"


def rect(x, y, w, h):
    return {"x": rnd(x), "y": rnd(y), "w": rnd(w), "h": rnd(h)}


class Layout:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.cls = classify(w, h)
        self.cards = {}  # id -> {"attention", "recency", "slot"}
        self.counter = 0
        self.maximized = None

    # ----- slots -----
    def slot_count(self):
        return len(C["slots"][self.cls])

    def peek_max(self):
        return C["peek"]["sMax"] if self.cls == "S" else C["peek"]["max"]

    def stack(self, slot):
        return sorted((i for i, c in self.cards.items() if c["slot"] == slot), key=lambda i: self.cards[i]["recency"])

    def choose_slot(self):
        count = self.slot_count()
        for slot in range(count):
            if not self.stack(slot):
                return slot
        stacks = [(slot, self.stack(slot)) for slot in range(count)]
        eligible = [s for s in stacks if sum(self.cards[i]["attention"] for i in s[1]) < self.peek_max()] or stacks
        def key(entry):
            slot, ids = entry
            top = self.cards[ids[-1]]
            return (1 if top["attention"] else 0, top["recency"], slot)
        return min(eligible, key=key)[0]

    def add(self, id_, attention, explicit=False):
        if id_ in self.cards:
            self.cards[id_]["attention"] = attention
            if explicit:
                self.raise_(id_)
            return
        self.counter += 1
        self.cards[id_] = {"attention": attention, "recency": self.counter, "slot": None}
        self.cards[id_]["slot"] = self.choose_slot()

    def remove(self, id_):
        self.cards.pop(id_, None)
        if self.maximized == id_:
            self.maximized = None

    def raise_(self, id_):
        if id_ in self.cards:
            self.counter += 1
            self.cards[id_]["recency"] = self.counter

    def set_attention(self, id_, attention):
        if id_ in self.cards:
            self.cards[id_]["attention"] = attention

    def maximize(self, id_):
        self.maximized = id_ if id_ in self.cards else None

    def resize(self, w, h):
        self.w, self.h = w, h
        cls = classify(w, h)
        if cls != self.cls:
            self.cls = cls  # a new class reassigns every card by recency, oldest first
            order = sorted(self.cards, key=lambda i: self.cards[i]["recency"])
            for i in order:
                self.cards[i]["slot"] = None
            for i in order:
                self.cards[i]["slot"] = self.choose_slot()

    # ----- geometry -----
    def orb(self):
        w, h, o = self.w, self.h, C["orb"]
        docked = self.maximized is not None or (self.cls == "S" and bool(self.cards))
        if docked:
            d = o["docked"]
            return {"x": rnd(w / 2), "y": rnd(o["dockedTop"] + d / 2), "size": d, "mode": "docked"}
        d = orb_size(h)
        if self.cls == "M":
            d = min(d, o["mMax"])
            return {"x": rnd(w / 2), "y": rnd(o["mTop"] + d / 2), "size": rnd(d), "mode": "upper"}
        if self.cls == "L2" and w < o["narrowLWidth"]:
            d = min(d, o["narrowL"])
        return {"x": rnd(w / 2), "y": rnd(h / 2), "size": rnd(d), "mode": "center"}

    def zone(self, orb):
        side, zone = C["zone"]["side"], C["zone"]
        d = orb["size"]
        if orb["mode"] == "docked":
            return {"x": rnd(self.w / 2 - d / 2 - side), "y": C["orb"]["dockedTop"], "w": rnd(d + 2 * side), "h": d}
        text = zone["mTextHeight"] if orb["mode"] == "upper" else zone["textHeight"]
        return {"x": rnd(self.w / 2 - d / 2 - side), "y": rnd(orb["y"] - d / 2), "w": rnd(d + 2 * side), "h": rnd(d + text)}

    def slot_boxes(self, orb, zone):
        w, h, k = self.w, self.h, C["card"]
        cls, names = self.cls, C["slots"][self.cls]
        if cls == "S":
            top = C["orb"]["dockedTop"] + C["orb"]["docked"] + C["s"]["gapBelowOrb"]
            m = C["s"]["margin"]
            return [rect(m, top, w - 2 * m, max(0, h - top - m))], h
        if cls == "M":
            m, gap = C["m"]["margin"], C["m"]["columnGap"]
            cw = (w - 2 * m - gap) / 2
            r = C["rows"]["M"]
            ch = clamp(r["min"], r["fraction"] * h, r["max"])
            y0 = zone["y"] + zone["h"] + k["rowGap"]
            boxes = []
            for name in names:
                col, row = (0 if name.startswith("col1") else 1), (0 if name.endswith("row1") else 1)
                boxes.append(rect(m + col * (cw + gap), y0 + row * (ch + k["rowGap"]), cw, ch))
            return boxes, max(h, rnd(y0 + 2 * ch + k["rowGap"] + m))
        half = zone["w"] / 2
        avail = w / 2 - half - k["gap"] - k["margin"]
        cw = min(clamp(k["minWidth"][cls], k["fraction"] * w, k["maxWidth"]), avail)
        left, right = w / 2 - half - k["gap"] - cw, w / 2 + half + k["gap"]
        if cls == "XL3":
            r = C["rows"]["XL3"]; ch = clamp(r["min"], r["fraction"] * h, r["max"])
            total = 3 * ch + 2 * k["rowGap"]; top = (h - total) / 2
            ys = {"upper": top, "middle": top + ch + k["rowGap"], "lower": top + 2 * (ch + k["rowGap"])}
        elif cls == "L2":
            r = C["rows"]["L2"]; ch = min(r["fraction"] * h, r["max"])
            total = 2 * ch + k["rowGap"]; top = (h - total) / 2
            ys = {"upper": top, "lower": top + ch + k["rowGap"]}
        else:
            ch = C["rows"]["L1"]["fraction"] * h
            ys = {"row": (h - ch) / 2}
        boxes = []
        for name in names:
            side, _, row = name.partition("-")
            boxes.append(rect(left if side == "left" else right, ys[row or "row"], cw, ch))
        return boxes, h

    def state(self):
        orb = self.orb()
        zone = self.zone(orb)
        boxes, content = self.slot_boxes(orb, zone)
        order = sorted(self.cards, key=lambda i: self.cards[i]["recency"])
        z = {i: n + 1 for n, i in enumerate(order)}
        placements = []
        if self.maximized is not None:
            top = C["orb"]["dockedTop"] + C["orb"]["docked"] + C["s"]["gapBelowOrb"]
            m = C["card"]["margin"] if self.cls != "S" else C["s"]["margin"]
            full = rect(m, top, self.w - 2 * m, max(0, self.h - top - m))
            for i in order:
                shown = i == self.maximized
                placements.append({"id": i, "slot": self.cards[i]["slot"], "z": z[i], "covered": False, "hidden": not shown, "rect": full if shown else None})
        else:
            strip = C["peek"]["sStrip"] if self.cls == "S" else C["peek"]["strip"]
            for slot, box in enumerate(boxes):
                ids = self.stack(slot)
                if not ids:
                    continue
                covered = ids[:-1]
                attention = sorted((i for i in covered if self.cards[i]["attention"]), key=lambda i: -self.cards[i]["recency"])
                others = sorted((i for i in covered if not self.cards[i]["attention"]), key=lambda i: -self.cards[i]["recency"])
                chosen = (attention + others)[: self.peek_max()]
                shown = sorted(chosen, key=lambda i: self.cards[i]["recency"])
                for n, i in enumerate(shown):
                    placements.append({"id": i, "slot": slot, "z": z[i], "covered": True, "hidden": False, "rect": rect(box["x"], box["y"] + strip * n, box["w"], strip)})
                for i in covered:
                    if i not in chosen:
                        placements.append({"id": i, "slot": slot, "z": z[i], "covered": True, "hidden": True, "rect": None})
                p = len(shown)
                placements.append({"id": ids[-1], "slot": slot, "z": z[ids[-1]], "covered": False, "hidden": False,
                                   "rect": {"x": box["x"], "y": box["y"] + strip * p, "w": box["w"], "h": max(0, box["h"] - strip * p)}})
        placements.sort(key=lambda p: p["z"])
        return {"class": self.cls, "orb": orb, "zone": zone, "contentHeight": content, "maximized": self.maximized, "placements": placements}

    def apply(self, step):
        op = step["op"]
        if op == "add":
            self.add(step["id"], step.get("attention", False), step.get("explicit", False))
        elif op == "remove":
            self.remove(step["id"])
        elif op == "raise":
            self.raise_(step["id"])
        elif op == "attention":
            self.set_attention(step["id"], step["value"])
        elif op == "resize":
            self.resize(step["w"], step["h"])
        elif op == "maximize":
            self.maximize(step.get("id"))
        return self.state()


def add(id_, attention=False, explicit=False):
    return {"op": "add", "id": id_, "attention": attention, "explicit": explicit}


def many(n, prefix="c"):
    return [add(f"{prefix}{i}") for i in range(1, n + 1)]


VIEWPORTS = [(1440, 800), (1280, 760), (1280, 759), (1279, 800), (1000, 700), (960, 640), (900, 600), (899, 700), (820, 1030), (600, 800), (599, 800), (390, 720), (844, 350), (667, 340), (1440, 500), (1920, 1000)]

SEQUENCES = [
    ("XL: cards take slots center-out, right then left", (1440, 800), many(6)),
    ("XL: the seventh card overlaps the stack with the oldest top card", (1440, 800), many(8)),
    ("L: four slots then overlap", (1024, 700), many(6)),
    ("short window: one row, two slots", (844, 350), many(4)),
    ("M: two columns under the orb", (820, 1030), many(5)),
    ("S: a single stack with peek strips above the front card", (390, 720), many(7)),
    ("slots are sticky and a freed slot is reused", (1440, 800), many(4) + [{"op": "remove", "id": "c2"}, add("n1"), {"op": "remove", "id": "c1"}, {"op": "remove", "id": "c3"}, add("n2"), add("n3")]),
    ("overlap avoids a stack whose top card needs the user", (1024, 700), [add("a1", True), add("a2", True), add("a3"), add("a4"), add("x1"), add("x2")]),
    ("overlap chooses the oldest top when every top needs the user", (1024, 700), [add(f"g{i}", True) for i in range(1, 5)] + [add("x1")]),
    ("covered cards that need the user get strips first", (1024, 700), many(4) + [{"op": "attention", "id": "c1", "value": True}, add("p1"), add("p2"), add("p3"), add("p4"), add("p5"), add("p6"), add("p7")]),
    ("raising a peeking card puts it on top of its stack", (1024, 700), many(6) + [{"op": "raise", "id": "c1"}, add("late")]),
    ("an explicit show of an existing card raises it", (1440, 800), many(3) + [add("c1", False, True)]),
    ("a window that gets narrower reassigns cards by recency", (1440, 800), many(5) + [{"op": "resize", "w": 820, "h": 1030}, {"op": "resize", "w": 390, "h": 720}, {"op": "resize", "w": 1440, "h": 800}]),
    ("resizing inside a class keeps slots", (1440, 800), many(3) + [{"op": "resize", "w": 1500, "h": 900}, {"op": "resize", "w": 1290, "h": 770}]),
    ("maximized card fills the stage and the orb docks", (1440, 800), many(3) + [{"op": "maximize", "id": "c2"}, {"op": "maximize"}]),
    ("closing the maximized card ends maximize", (1024, 700), many(2) + [{"op": "maximize", "id": "c1"}, {"op": "remove", "id": "c1"}]),
    ("S: the orb docks when a card opens and returns when the last closes", (390, 720), [add("a"), {"op": "remove", "id": "a"}]),
    ("L: removing a covered card closes the gap", (1024, 700), many(6) + [{"op": "remove", "id": "c1"}]),
]


def main():
    viewports = []
    for w, h in VIEWPORTS:
        layout = Layout(w, h)
        viewports.append({"w": w, "h": h, "state": layout.state()})
    sequences = []
    for name, (w, h), steps in SEQUENCES:
        layout = Layout(w, h)
        out = [{**step, "state": layout.apply(step)} for step in steps]
        sequences.append({"name": name, "w": w, "h": h, "steps": out})
    fixture = {"description": "Generated by scripts/generate-card-layout-fixture.py (reference model for .kiro/specs/card-layout). Do not edit by hand.",
               "viewports": viewports, "sequences": sequences}
    (ROOT / "shared/fixtures/card-layout.json").write_text(json.dumps(fixture, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"wrote {len(viewports)} viewports and {len(sequences)} sequences")


if __name__ == "__main__":
    main()
