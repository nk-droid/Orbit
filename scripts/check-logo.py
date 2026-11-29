#!/usr/bin/env python3
"""Every copy of the Orbit logo is the same drawing as frontends/web/public/favicon.svg: a solid centre, a tilted ring and the orange dot
on the ring's tip. The copies are hand-drawn in four languages, so this reads each one's numbers. From the repo root: python3 scripts/check-logo.py"""
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = "frontends/android/app/src/main"
problems = []


def read(path):
    return (ROOT / path).read_text()


def need(path, text, *parts):
    problems.extend(f"{path}: missing {part!r}" for part in parts if part not in text)


favicon = read("frontends/web/public/favicon.svg")
core = re.search(r'<circle cx="16" cy="16" r="([\d.]+)" fill="(#\w+)"', favicon)
ring = re.search(r'<ellipse cx="16" cy="16" rx="([\d.]+)" ry="([\d.]+)" transform="rotate\((-?[\d.]+) 16 16\)" stroke="(#\w+)" stroke-width="([\d.]+)"', favicon)
dot = re.search(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" fill="(#\w+)"', favicon[core.end():])
scale = float(re.search(r"scale\(([\d.]+)\)", favicon)[1])
r, accent = float(core[1]), core[2]
rx, ry, tilt, stroke = float(ring[1]), float(ring[2]), float(ring[3]), ring[5]
dx, dy, dr, warm = float(dot[1]) - 16, float(dot[2]) - 16, float(dot[3]), dot[4]
n = lambda value: f"{round(value, 4):g}"
circle = lambda x, y, rad, rad2=None: f"M{n(x + rad)},{n(y)}a{n(rad)},{n(rad2 or rad)} 0,1 1,{n(-2 * rad)} 0a{n(rad)},{n(rad2 or rad)} 0,1 1,{n(2 * rad)} 0"

# Headers and welcome screens
path = "frontends/web/src/components/OrbitOrb.tsx"
need(path, read(path), f'cx="16" cy="16" r="{n(r)}" fill="var(--glass-accent)"', f'rx="{n(rx)}" ry="{n(ry)}" transform="rotate({n(tilt)} 16 16)" stroke="var(--glass-accent)" strokeWidth="{stroke}"',
     f'cx="{dot[1]}" cy="{dot[2]}" r="{n(dr)}" fill="var(--warm)"')
need("frontends/web/src/styles/global.css", read("frontends/web/src/styles/global.css"), f"--warm:{warm}")
path = f"{ANDROID}/kotlin/com/orbit/app/OrbitPresence.kt"
need(path, read(path), f"drawCircle(palette.accent, {n(r)}f * unit, center)", f"rotate({n(tilt)}f) {{ drawOval(palette.accent, center - Offset({n(rx)}f * unit, {n(ry)}f * unit), Size({n(2 * rx)}f * unit, {n(2 * ry)}f * unit), style = Stroke({stroke}f * unit)) }}",
     f"drawCircle(palette.warm, {n(dr)}f * unit, center + Offset({n(dx)}f * unit, {n(dy)}f * unit))")
path = "frontends/macos/Orbit/Design/OrbitGlass.swift"
need(path, read(path), f"CGRect(x: {n(-r)}, y: {n(-r)}, width: {n(2 * r)}, height: {n(2 * r)})), with: .color(accent))", f"ring.rotate(by: .degrees({n(tilt)}))",
     f"CGRect(x: {n(-rx)}, y: {n(-ry)}, width: {n(2 * rx)}, height: {n(2 * ry)})), with: .color(accent), lineWidth: {stroke})",
     f'CGRect(x: {n(dx - dr)}, y: {n(dy - dr)}, width: {n(2 * dr)}, height: {n(2 * dr)})), with: .color(OrbitGlassDesign.color("warm")))')
glass = read("shared/design/glass.json").lower()
need("shared/design/glass.json", glass, f'"accent": "{accent}"', f'"warm": "{warm}"')
# Android icons. The status bar draws every icon in one colour, so that one has the shape only.
paths = [circle(16, 16, r), circle(16, 16, rx, ry), circle(16 + dx, 16 + dy, dr)]
for name, colours in (("ic_orbit_foreground", [accent.upper(), warm.upper()]), ("ic_orbit_notification", [])):
    path = f"{ANDROID}/res/drawable/{name}.xml"
    need(path, read(path), *paths, f'android:rotation="{n(tilt)}"', *colours)
need(f"{ANDROID}/res/drawable/ic_orbit_foreground.xml", read(f"{ANDROID}/res/drawable/ic_orbit_foreground.xml"), f'android:scaleX="{scale / 512 * 72}"')
need(f"{ANDROID}/AndroidManifest.xml", read(f"{ANDROID}/AndroidManifest.xml"), 'android:icon="@mipmap/ic_launcher"')
need(f"{ANDROID}/res/mipmap-anydpi/ic_launcher.xml", read(f"{ANDROID}/res/mipmap-anydpi/ic_launcher.xml"), "@drawable/ic_orbit_foreground", "@color/orbit_canvas")
for source in sorted((ROOT / ANDROID / "kotlin").rglob("*.kt")):
    for icon in re.findall(r"setSmallIcon\(([^)]*)\)", source.read_text()):
        if icon != "R.drawable.ic_orbit_notification":
            problems.append(f"{source.name}: notification icon {icon}")
# Docs diagrams
need("docs/diagrams/artwork.mjs", read("docs/diagrams/artwork.mjs"), f'cx="16" cy="16" r="{n(r)}" fill="{accent}"', f'rx="{n(rx)}" ry="{n(ry)}" transform="rotate({n(tilt)} 16 16)"', f'cx="{dot[1]}" cy="{dot[2]}" r="{n(dr)}" fill="{warm}"')


# Mac and iPhone icons: the pixels themselves.
def png(data):
    at, chunks, head = 8, b"", None
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        if kind == b"IHDR": head = struct.unpack(">IIBBBBB", data[at + 8:at + 21])
        if kind == b"IDAT": chunks += data[at + 8:at + 8 + size]
        at += size + 12
    width, height, _, colour, *_ = head
    step = {2: 3, 6: 4}[colour]; raw = zlib.decompress(chunks); row = bytearray(width * step); rows = []
    for y in range(height):
        start = y * (width * step + 1); mode, line = raw[start], bytearray(raw[start + 1:start + 1 + width * step])
        for i in range(len(line)):
            a, b, c = line[i - step] if i >= step else 0, row[i], row[i - step] if i >= step else 0
            if mode == 1: line[i] = (line[i] + a) & 255
            elif mode == 2: line[i] = (line[i] + b) & 255
            elif mode == 3: line[i] = (line[i] + (a + b) // 2) & 255
            elif mode == 4:
                p = a + b - c; line[i] = (line[i] + (a if abs(p - a) <= abs(p - b) and abs(p - a) <= abs(p - c) else b if abs(p - b) <= abs(p - c) else c)) & 255
        row = line; rows.append(line)
    return width, colour, lambda x, y: tuple(rows[y][x * step:x * step + 3])


def icon(path, data, side, opaque):
    width, colour, at = png(data); rgb = lambda value: tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    if width != side or (colour == 2) != opaque: problems.append(f"{path}: {width} px, {'opaque' if colour == 2 else 'with transparency'}"); return
    unit, middle = side * scale / 512, side / 2
    # The centre, the middle of the dot, its outer edge (past the ring) and a point just beyond it.
    tip = (dx ** 2 + dy ** 2) ** .5
    for label, x, y, want in (("centre", 0, 0, accent), ("dot", dx, dy, warm), ("dot's outer edge", dx * (1 + .75 * dr / tip), dy * (1 + .75 * dr / tip), warm),
                              ("outside the dot", dx * (1 + 1.6 * dr / tip), dy * (1 + 1.6 * dr / tip), "#04070c"), ("between centre and ring", 7.5 * dx / tip, 7.5 * dy / tip, "#04070c")):
        seen = at(int(middle + x * unit), int(middle + y * unit))
        if max(abs(a - b) for a, b in zip(seen, rgb(want))) > 3: problems.append(f"{path}: {label} is {seen}, expected {rgb(want)}")


icon("shared/design/OrbitAppIcon.png", (ROOT / "shared/design/OrbitAppIcon.png").read_bytes(), 1024, True)
icns = (ROOT / "shared/design/Orbit.icns").read_bytes(); at = 8; large = None
while at < len(icns):
    kind, size = struct.unpack(">4sI", icns[at:at + 8])
    if kind in (b"ic10", b"ic09"): large = (1024 if kind == b"ic10" else 512, icns[at + 8:at + size]) if large is None or kind == b"ic10" else large
    at += size
icon("shared/design/Orbit.icns", large[1], large[0], False)
need("scripts/run-ios.sh", read("scripts/run-ios.sh"), "shared/design/OrbitAppIcon.png")
need("scripts/run-macos.sh", read("scripts/run-macos.sh"), "shared/design/Orbit.icns")
if problems:
    print("\n".join(problems)); print(f"ORBIT_LOGO_CHECK failure: {len(problems)} difference(s) from favicon.svg."); sys.exit(1)
print("ORBIT_LOGO_CHECK success: the web, Android, Mac and iPhone headers, the Android launcher and notification icons, the Mac and iPhone app icons and the docs diagrams draw the logo in favicon.svg, orange dot included.")
