#!/usr/bin/env python3
"""The orb's motion, as a reference for the three clients (orb-motion.ts, OrbMotion.kt, OrbitMotion.swift). Writes
shared/fixtures/orb-motion.json, which each client replays. From the repo root: python3 scripts/generate-orb-motion-fixture.py [--check]

Nothing jumps: what a phase asks for is approached on a critically damped spring, and every angle is accumulated from its
current speed, so a change of state or speed morphs from wherever the orb is."""
import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "shared/fixtures/orb-motion.json"
WEIGHTS = ("work", "speak", "listen", "approval", "error", "calm")
RATES = ("outerRate", "innerRate", "waveRate", "breathRate")
MORPH, SPIN, MAX_STEP, COMET_RATE, HEAD, BARS = 8, 5, .1, 225, 52, 48
TURN = 2 * math.pi


def target(phase):
    busy = phase in ("connecting", "working")
    return {"work": phase == "working", "speak": phase == "speaking", "listen": phase == "listening", "approval": phase == "approval", "error": phase == "error",
            "calm": phase in ("idle", "standby"), "outerRate": 150 if busy else 360 / 26, "innerRate": -100 if busy else -360 / 38,
            "waveRate": 8 if phase == "speaking" else 3, "breathRate": {"speaking": 5.7, "approval": 2.85, "working": TURN / 1.6}.get(phase, 1.35)}


def smooth(x): return x * x * (3 - 2 * x)
def clamp(x, low=0, high=1): return min(high, max(low, x))


class Orb:
    def __init__(self, phase):
        self.x = {key: float(value) for key, value in target(phase).items()}
        self.v = dict.fromkeys(self.x, 0.)
        self.outer = self.inner = self.comet = self.wave = self.breath = 0.

    def step(self, phase, seconds):
        dt, want = clamp(seconds, 0, MAX_STEP), target(phase)
        for key in self.x:
            omega = MORPH if key in WEIGHTS else SPIN
            away = self.x[key] - want[key]; pull = self.v[key] + omega * away; fade = math.exp(-omega * dt)
            self.x[key] = want[key] + (away + pull * dt) * fade
            self.v[key] = (self.v[key] - pull * omega * dt) * fade
        self.outer = (self.outer + self.x["outerRate"] * dt) % 360
        self.inner = (self.inner + self.x["innerRate"] * dt) % 360
        self.comet = (self.comet + COMET_RATE * dt) % 360
        self.wave = (self.wave + self.x["waveRate"] * dt) % TURN
        self.breath = (self.breath + self.x["breathRate"] * dt) % TURN

    def sweep(self, index):
        """1 as the comet's head passes a bar, fading over the next 108°, with a rise in the 48° before it."""
        behind = (HEAD + self.comet - (index * 360 / BARS - 90)) % 360
        return smooth(1 - behind / 108) if behind <= 108 else smooth(1 - (360 - behind) / 48) if behind >= 312 else 0.

    def bar(self, index):
        wave, sweep, x = (math.sin(self.wave + index * 1.7) + 1) / 2, self.sweep(index), self.x
        return (clamp(.14 + x["speak"] * .86 * wave + x["listen"] * (.36 * wave - .04) + x["work"] * .48 * sweep, .05),
                clamp(.3 + x["speak"] * .65 + x["listen"] * .4 + x["work"] * .65 * sweep))

    def view(self):
        n = lambda value: round(value, 6) + 0.
        return {"outer": n(self.outer), "inner": n(self.inner), "comet": n(self.comet), "cometOpacity": n(clamp(self.x["work"])), "ring": n(clamp(.22 + .48 * self.x["approval"] + .12 * self.x["work"])),
                "pulse": n(.98 + math.sin(self.breath) * .08), "warm": n(clamp(self.x["approval"])), "alert": n(clamp(self.x["error"])), "core": n(1 - .3 * clamp(self.x["calm"])),
                "bars": [[n(value) for value in self.bar(index)] for index in (0, 11, 29, 47)]}


RUNS = {
    "a conversation": ("idle", [("connecting", 1 / 60, 40), ("listening", 1 / 60, 90), ("working", 1 / 60, 120), ("speaking", 1 / 60, 150), ("approval", 1 / 60, 90), ("standby", 1 / 60, 120)]),
    "quick changes": ("standby", [("working", 1 / 60, 3), ("speaking", 1 / 60, 4), ("working", 1 / 60, 2), ("error", 1 / 60, 5), ("listening", 1 / 60, 3), ("idle", 1 / 60, 30)]),
    "120 frames a second": ("listening", [("working", 1 / 120, 200), ("listening", 1 / 120, 60)]),
    "uneven frames": ("working", [("speaking", .031, 12), ("speaking", .007, 20), ("working", .05, 9)]),
    "a long pause is one short step": ("idle", [("working", 12, 1), ("working", 1 / 60, 1), ("idle", -3, 1)]),
}


def build():
    runs = []
    for name, (start, steps) in RUNS.items():
        orb, expect = Orb(start), []
        for phase, dt, count in steps:
            for _ in range(count): orb.step(phase, dt)
            expect.append(orb.view())
        runs.append({"name": name, "start": start, "steps": [{"phase": phase, "dt": dt, "count": count} for phase, dt, count in steps], "expect": expect})
    return json.dumps({"description": "Recorded by scripts/generate-orb-motion-fixture.py. After each step of a run, `expect` is what the orb shows; `bars` are [length 0-1, opacity] of bars 0, 11, 29 and 47.",
                       # The most any value may change in one 1/60 s frame, on any change of phase.
                       "perFrame": {"degrees": 2.6, "opacity": .09, "length": .15, "pulse": .009}, "runs": runs}, indent=1) + "\n"


if __name__ == "__main__":
    text = build()
    if "--check" in sys.argv:
        if OUT.read_text() != text: print("shared/fixtures/orb-motion.json is out of date; run scripts/generate-orb-motion-fixture.py."); sys.exit(1)
        print("ORBIT_ORB_MOTION_FIXTURE_CHECK success")
    else: OUT.write_text(text); print(f"wrote {OUT.name}: {len(text)} characters")
