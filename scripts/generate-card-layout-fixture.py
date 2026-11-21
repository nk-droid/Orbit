#!/usr/bin/env python3
"""Reference model for the Orbit card stage layout (spec: .kiro/specs/card-layout/design.md).

Writes shared/fixtures/card-layout.json, which web (card-layout.ts), Android (CardLayout.kt)
and macOS (CardLayout.swift) replay. Change the rules here first, regenerate, then make
every platform pass:  python3 scripts/generate-card-layout-fixture.py

Cards are independent: every card on the stage is a full card. Cards pop out of the orb into
slots at the far left and right edges of the screen; when every slot is taken a new card is
offset ("cascaded") from a slot so its predecessor stays visible. A card the user drags by its
header keeps the position it was dropped at and gives its slot up.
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
        self.cards = {}  # id -> {"attention", "recency", "slot", "level", "pos"}
        self.counter = 0
        self.maximized = None

    # ----- slots -----
    def slot_count(self):
        return len(C["slots"][self.cls])

    def stack(self, slot):
        """Cards placed in a slot, oldest first. A dragged card has no slot."""
        return sorted((i for i, c in self.cards.items() if c["pos"] is None and c["slot"] == slot), key=lambda i: self.cards[i]["recency"])

    def choose_place(self):
        """A free slot first. Otherwise the slot whose front card is calmest, then oldest, at its lowest free cascade level."""
        count = self.slot_count()
        for slot in range(count):
            if not self.stack(slot):
                return slot, 0

        def key(slot):
            top = self.cards[self.stack(slot)[-1]]
            return (1 if top["attention"] else 0, top["recency"], slot)

        slot = min(range(count), key=key)
        used = {self.cards[i]["level"] for i in self.stack(slot)}
        level = 0
        while level in used:
            level += 1
        return slot, level

    def place(self, id_):
        self.cards[id_]["slot"], self.cards[id_]["level"] = self.choose_place()

    def add(self, id_, attention, explicit=False):
        if id_ in self.cards:
            self.cards[id_]["attention"] = attention
            if explicit:
                self.raise_(id_)
            return
        self.counter += 1
        self.cards[id_] = {"attention": attention, "recency": self.counter, "slot": -1, "level": 0, "pos": None}
        self.place(id_)

    def remove(self, id_):
        self.cards.pop(id_, None)
        if self.maximized == id_:
            self.maximized = None

    def raise_(self, id_):
        if id_ in self.cards:
            self.counter += 1
            self.cards[id_]["recency"] = self.counter

    def move(self, id_, x, y):
        """The user dropped a card dragged by its header: it keeps that top-left corner, leaves its slot and comes to the front."""
        if id_ in self.cards:
            self.cards[id_].update(pos=(rnd(x), rnd(y)), slot=-1, level=0)
            self.raise_(id_)

    def set_attention(self, id_, attention):
        if id_ in self.cards:
            self.cards[id_]["attention"] = attention

    def maximize(self, id_):
        self.maximized = id_ if id_ in self.cards else None

    def resize(self, w, h):
        self.w, self.h = w, h
        cls = classify(w, h)
        if cls != self.cls:
            # A new class reassigns every slotted card by recency, oldest first. Dragged cards keep their place.
            self.cls = cls
            order = [i for i in sorted(self.cards, key=lambda i: self.cards[i]["recency"]) if self.cards[i]["pos"] is None]
            for i in order:
                self.cards[i]["slot"] = -1
            for i in order:
                self.place(i)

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

    def slot_boxes(self, zone):
        """Each slot's box and lane, plus the content height. A lane is where a cascaded card may sit:
        (xmin, xmax, ymin, ymax, direction), with direction +1 for a shift to the right."""
        w, h, k = self.w, self.h, C["card"]
        cls, names = self.cls, C["slots"][self.cls]
        if cls == "S":
            top = C["orb"]["dockedTop"] + C["orb"]["docked"] + C["s"]["gapBelowOrb"]
            m = C["s"]["margin"]
            box = rect(m, top, w - 2 * m, max(0, h - top - m))
            return [(box, (box["x"], box["x"], box["y"], box["y"], 1))], h
        if cls == "M":
            m, gap = C["m"]["margin"], C["m"]["columnGap"]
            cw = (w - 2 * m - gap) / 2
            r = C["rows"]["M"]
            ch = clamp(r["min"], r["fraction"] * h, r["max"])
            y0 = zone["y"] + zone["h"] + k["rowGap"]
            content = max(h, rnd(y0 + 2 * ch + k["rowGap"] + m))
            out = []
            for name in names:
                col, row = (0 if name.startswith("col1") else 1), (0 if name.endswith("row1") else 1)
                box = rect(m + col * (cw + gap), y0 + row * (ch + k["rowGap"]), cw, ch)
                ymin, ymax = rnd(y0), max(box["y"], content - m - box["h"])
                if col == 0:
                    lane = (box["x"], max(box["x"], w - m - box["w"]), ymin, ymax, 1)
                else:
                    lane = (min(box["x"], m), box["x"], ymin, ymax, -1)
                out.append((box, lane))
            return out, content
        half = zone["w"] / 2
        avail = w / 2 - half - k["gap"] - k["margin"]
        cw = rnd(min(clamp(k["minWidth"][cls], k["fraction"] * w, k["maxWidth"]), avail))  # whole units, so both edge margins are exact
        left, right = k["margin"], w - k["margin"] - cw  # the far edges of the screen
        if cls in ("XL3", "L2"):  # two big cards per side, upper and lower
            r = C["rows"][cls]
            ch = min(r["fraction"] * h, r["max"])
            top = (h - (2 * ch + k["rowGap"])) / 2
            ys = {"upper": top, "lower": top + ch + k["rowGap"]}
        else:
            ch = C["rows"]["L1"]["fraction"] * h
            ys = {"row": (h - ch) / 2}
        out = []
        for name in names:
            side, _, row = name.partition("-")
            box = rect(left if side == "left" else right, ys[row or "row"], cw, ch)
            ymin, ymax = min(box["y"], k["margin"]), max(box["y"], h - k["margin"] - box["h"])
            if side == "left":
                lane = (box["x"], max(box["x"], zone["x"] - k["gap"] - box["w"]), ymin, ymax, 1)
            else:
                lane = (min(box["x"], zone["x"] + zone["w"] + k["gap"]), box["x"], ymin, ymax, -1)
            out.append((box, lane))
        return out, h

    def cascade(self, box, lane, level):
        """Level n is offset n steps toward the orb and down (up when there is no room below), clamped to the lane."""
        if level == 0:
            return dict(box)
        if self.cls == "S":
            # A phone has no room beside the card: each later card starts one step lower and is that much shorter
            # (at most half the box), so the header of every earlier card stays visible and can be pressed.
            off = min(C["cascade"]["step"] * level, box["h"] // 2)
            return {"x": box["x"], "y": box["y"] + off, "w": box["w"], "h": box["h"] - off}
        xmin, xmax, ymin, ymax, direction = lane
        step = C["cascade"]["step"] * level
        x = clamp(xmin, box["x"] + direction * step, xmax)
        y = box["y"] + step
        if y > ymax:
            y = box["y"] - step
        y = clamp(ymin, y, ymax)
        return {"x": x, "y": y, "w": box["w"], "h": box["h"]}

    def state(self):
        orb = self.orb()
        zone = self.zone(orb)
        slots, content = self.slot_boxes(zone)
        order = sorted(self.cards, key=lambda i: self.cards[i]["recency"])
        z = {i: n + 1 for n, i in enumerate(order)}

        def entry(i, hidden, r):
            c = self.cards[i]
            return {"id": i, "slot": c["slot"], "z": z[i], "level": c["level"], "moved": c["pos"] is not None, "hidden": hidden, "rect": r}

        placements = []
        if self.maximized is not None:
            top = C["orb"]["dockedTop"] + C["orb"]["docked"] + C["s"]["gapBelowOrb"]
            m = C["card"]["margin"] if self.cls != "S" else C["s"]["margin"]
            full = rect(m, top, self.w - 2 * m, max(0, self.h - top - m))
            for i in order:
                shown = i == self.maximized
                placements.append(entry(i, not shown, full if shown else None))
        else:
            size = slots[0][0]
            for i in order:
                c = self.cards[i]
                if c["pos"] is not None:
                    x = clamp(0, c["pos"][0], max(0, self.w - size["w"]))
                    y = clamp(0, c["pos"][1], max(0, content - size["h"]))
                    placements.append(entry(i, False, {"x": x, "y": y, "w": size["w"], "h": size["h"]}))
                else:
                    box, lane = slots[c["slot"]]
                    placements.append(entry(i, False, self.cascade(box, lane, c["level"])))
        return {"class": self.cls, "orb": orb, "zone": zone, "contentHeight": content, "maximized": self.maximized, "placements": placements}

    def apply(self, step):
        op = step["op"]
        if op == "add":
            self.add(step["id"], step.get("attention", False), step.get("explicit", False))
        elif op == "remove":
            self.remove(step["id"])
        elif op == "raise":
            self.raise_(step["id"])
        elif op == "move":
            self.move(step["id"], step["x"], step["y"])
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


def move(id_, x, y):
    return {"op": "move", "id": id_, "x": x, "y": y}


VIEWPORTS = [(1440, 800), (1280, 760), (1280, 759), (1279, 800), (1000, 700), (960, 640), (900, 600), (899, 700), (820, 1030), (600, 800), (599, 800), (390, 720), (844, 350), (667, 340), (1440, 500), (1920, 1000)]

SEQUENCES = [
    ("XL: four big cards at the screen edges, two per side", (1440, 800), many(4)),
    ("XL: the fifth card and later cascade over the oldest cards, which stay open behind", (1440, 800), many(9)),
    ("L: four edge slots, then cascade", (1024, 700), many(6)),
    ("short window: one row, two slots, cascades stay off the orb", (844, 350), many(5)),
    ("M: two columns under the orb", (820, 1030), many(5)),
    ("S: later cards open over the earlier card", (390, 720), many(3)),
    ("slots are sticky and a freed slot is reused", (1440, 800), many(4) + [{"op": "remove", "id": "c2"}, add("n1"), {"op": "remove", "id": "c1"}, {"op": "remove", "id": "c3"}, add("n2"), add("n3")]),
    ("cascade avoids a slot whose front card needs the user", (1024, 700), [add("a1", True), add("a2", True), add("a3"), add("a4"), add("x1"), add("x2")]),
    ("cascade chooses the oldest front card when every one needs the user", (1024, 700), [add(f"g{i}", True) for i in range(1, 5)] + [add("x1")]),
    ("a cascaded card takes the lowest free level", (1024, 700), many(9) + [{"op": "remove", "id": "c5"}, add("n1")]),
    ("raising a card brings it to the front without moving it", (1024, 700), many(6) + [{"op": "raise", "id": "c1"}, add("late")]),
    ("an explicit show of an existing card raises it", (1440, 800), many(3) + [add("c1", False, True)]),
    ("a window that gets narrower reassigns cards by recency", (1440, 800), many(5) + [{"op": "resize", "w": 820, "h": 1030}, {"op": "resize", "w": 390, "h": 720}, {"op": "resize", "w": 1440, "h": 800}]),
    ("resizing inside a class keeps slots", (1440, 800), many(3) + [{"op": "resize", "w": 1500, "h": 900}, {"op": "resize", "w": 1290, "h": 770}]),
    ("maximized card fills the stage and the orb docks", (1440, 800), many(3) + [{"op": "maximize", "id": "c2"}, {"op": "maximize"}]),
    ("closing the maximized card ends maximize", (1024, 700), many(2) + [{"op": "maximize", "id": "c1"}, {"op": "remove", "id": "c1"}]),
    ("S: the orb docks when a card opens and returns when the last closes", (390, 720), [add("a"), {"op": "remove", "id": "a"}]),
    ("a dragged card leaves its slot, comes to the front, and the next card takes the slot", (1440, 800), many(3) + [move("c1", 600, 300), add("n1")]),
    ("a dragged card is clamped to the stage and keeps its place across resizes", (1440, 800), many(1) + [move("c1", 5000, -50), {"op": "resize", "w": 1024, "h": 700}, {"op": "resize", "w": 820, "h": 1030}, {"op": "resize", "w": 1440, "h": 800}]),
    ("dragging a cascaded card frees its level", (1024, 700), many(6) + [move("c5", 40.4, 60.6), add("n1")]),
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
