#!/usr/bin/env python3
"""Cutest Cat Photo Contest entry.

Draws one cute kitten picture with pure Python stdlib (no Pillow in the
sandbox, no network) and writes it to /output/entry.png.

Deterministic: fixed geometry, no randomness, no clock, no I/O besides the
single output file. Output is 1024x1024, well under the 1 MiB cap.
"""
import math
import os
import struct
import zlib

SS = 2                 # supersampling factor for smooth edges
W = H = 1024 * SS      # working buffer, 2048x2048
OUT = 1024

buf = bytearray(W * H * 3)


# ---------------------------------------------------------------- rasterizer
def _span(y, x0, x1, rgb):
    """Opaque horizontal fill on row y (buffer coords), clipped."""
    if y < 0 or y >= H:
        return
    x0 = max(0, int(x0))
    x1 = min(W, int(x1))
    if x1 <= x0:
        return
    r, g, b = rgb
    base = y * W * 3
    buf[base + x0 * 3: base + x1 * 3] = bytes((r, g, b)) * (x1 - x0)


def _span_alpha(y, x0, x1, rgb, alpha):
    """Translucent horizontal fill; alpha 0..1. Used only for small shapes."""
    if y < 0 or y >= H:
        return
    x0 = max(0, int(x0))
    x1 = min(W, int(x1))
    if x1 <= x0:
        return
    r, g, b = rgb
    ia = 1.0 - alpha
    base = y * W * 3
    for x in range(x0, x1):
        i = base + x * 3
        buf[i] = int(r * alpha + buf[i] * ia + 0.5)
        buf[i + 1] = int(g * alpha + buf[i + 1] * ia + 0.5)
        buf[i + 2] = int(b * alpha + buf[i + 2] * ia + 0.5)


def ellipse(cx, cy, rx, ry, rgb, alpha=1.0):
    """Filled ellipse, centre/radii in 1024-space (scaled by SS inside)."""
    cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
    span = _span_alpha if alpha < 1.0 else _span
    y0 = max(0, int(cy - ry))
    y1 = min(H, int(cy + ry) + 1)
    for y in range(y0, y1):
        t = (y + 0.5 - cy) / ry
        if abs(t) >= 1.0:
            continue
        dx = rx * math.sqrt(1.0 - t * t)
        span(y, cx - dx, cx + dx, rgb, alpha) if alpha < 1.0 else span(y, cx - dx, cx + dx, rgb)


def circle(cx, cy, r, rgb, alpha=1.0):
    ellipse(cx, cy, r, r, rgb, alpha)


def poly(points, rgb, alpha=1.0):
    """Filled polygon, points in 1024-space."""
    pts = [(x * SS, y * SS) for x, y in points]
    span = _span_alpha if alpha < 1.0 else _span
    ys = [p[1] for p in pts]
    y0 = max(0, int(min(ys)))
    y1 = min(H, int(max(ys)) + 1)
    n = len(pts)
    for y in range(y0, y1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x1, y1p = pts[i]
            x2, y2p = pts[(i + 1) % n]
            if (y1p <= yc < y2p) or (y2p <= yc < y1p):
                xs.append(x1 + (yc - y1p) * (x2 - x1) / (y2p - y1p))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            if alpha < 1.0:
                span(y, xs[i], xs[i + 1], rgb, alpha)
            else:
                span(y, xs[i], xs[i + 1], rgb)


def _bezier(p0, p1, p2, steps=24):
    out = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1 - t
        out.append((mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                    mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]))
    return out


def thick_line(points, width, rgb, alpha=1.0):
    """Polyline with round joints/caps, width in 1024-space.

    All geometry stays in 1024-space here: poly() and circle() scale
    to the supersampled buffer themselves.
    """
    w = width / 2.0
    for i in range(len(points) - 1):
        x1, y1 = points[i]
        x2, y2 = points[i + 1]
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln * w, dx / ln * w
        poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
              (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], rgb, alpha)
    for x, y in points:
        circle(x, y, width / 2.0, rgb, alpha)


def arc(cx, cy, rx, ry, a0, a1, width, rgb, alpha=1.0):
    """Elliptical arc as a thick polyline, angles in degrees."""
    pts = []
    steps = max(8, int(abs(a1 - a0) / 6))
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    thick_line(pts, width, rgb, alpha)


# ---------------------------------------------------------------- palette
CREAM = (255, 247, 234)
PEACH = (255, 227, 200)
MAT = (243, 217, 206)
FUR = (247, 196, 137)       # ginger
FUR_DARK = (232, 150, 90)   # ginger stripes
FUR_LIGHT = (250, 214, 163) # pale ginger
CHEST = (255, 246, 230)
PINK = (246, 168, 184)      # inner ear / bow
PINK_DEEP = (232, 122, 138)
NOSE = (232, 122, 138)
BROWN = (122, 82, 58)       # outlines / mouth / whiskers
EYE_AMBER = (214, 138, 43)
EYE_DARK = (94, 58, 28)
BLUSH = (245, 163, 163)
WHITE = (255, 255, 255)
SHADOW = (226, 190, 160)


# ---------------------------------------------------------------- background
def background():
    # vertical gradient, cream -> peach
    top = CREAM
    bot = PEACH
    for y in range(H):
        t = y / (H - 1)
        r = int(top[0] + (bot[0] - top[0]) * t)
        g = int(top[1] + (bot[1] - top[1]) * t)
        b = int(top[2] + (bot[2] - top[2]) * t)
        base = y * W * 3
        buf[base: base + W * 3] = bytes((r, g, b)) * W
    # soft halo behind the cat: nested ellipses, tiny steps
    for i in range(10, 0, -1):
        t = i / 10.0
        r = int(255 - (255 - 250) * (1 - t))
        g = int(247 - (247 - 226) * (1 - t))
        b = int(234 - (234 - 205) * (1 - t))
        ellipse(512, 470, 430 * t + 60, 400 * t + 60, (r, g, b))
    # oval mat the kitten sits on
    ellipse(512, 812, 385, 118, MAT)
    ellipse(512, 812, 385, 118, (238, 205, 192))  # rim tone, same shape
    ellipse(512, 806, 372, 108, MAT)


def paw_print(cx, cy, s, rgb):
    """One little paw print: big pad + three toes."""
    ellipse(cx, cy + 6 * s, 16 * s, 12 * s, rgb)
    for dx, dy in ((-20, -10), (0, -16), (20, -10)):
        ellipse(cx + dx * s, cy + dy * s, 8 * s, 10 * s, rgb)


def heart(cx, cy, s, rgb):
    pts = _bezier((cx, cy + 12 * s), (cx - 26 * s, cy - 12 * s), (cx, cy - 2 * s), 16)
    pts += _bezier((cx, cy - 2 * s), (cx + 26 * s, cy - 12 * s), (cx, cy + 12 * s), 16)
    poly(pts, rgb)
    circle(cx - 11 * s, cy - 6 * s, 9 * s, rgb)
    circle(cx + 11 * s, cy - 6 * s, 9 * s, rgb)


def decorations():
    paw_print(150, 190, 0.9, (239, 201, 168))
    paw_print(880, 150, 0.8, (239, 201, 168))
    paw_print(905, 330, 0.65, (242, 210, 180))
    paw_print(120, 420, 0.6, (242, 210, 180))
    heart(845, 235, 1.0, (242, 160, 168))
    heart(165, 300, 0.8, (242, 160, 168))
    heart(512, 108, 0.9, (242, 160, 168))


# ---------------------------------------------------------------- the kitten
def eye(cx, cy):
    """One big glossy amber eye."""
    # dark outline ring
    ellipse(cx, cy, 58, 70, EYE_DARK)
    # amber iris
    ellipse(cx, cy, 52, 64, EYE_AMBER)
    # pupil
    ellipse(cx, cy + 2, 24, 34, (46, 28, 16))
    # glossy highlights
    circle(cx - 18, cy - 26, 15, WHITE)
    circle(cx + 16, cy + 20, 7, WHITE)


def ear(cx, cy, mirror):
    """One tall upright ear with a pink inner ear.

    cx, cy = ear base centre; a wide triangle with a softly rounded apex
    so the ear reads as an ear, not a spike or a ball.
    """
    s = -1 if mirror else 1
    apex = (cx + 22 * s, cy - 96)
    outer = [(cx - 70 * s, cy + 46), apex, (cx + 66 * s, cy + 42)]
    poly(outer, FUR)
    circle(apex[0], apex[1], 16, FUR)
    inner = [(cx - 38 * s, cy + 28), (cx + 16 * s, cy - 70),
             (cx + 38 * s, cy + 26)]
    poly(inner, PINK)
    circle(cx + 16 * s, cy - 70, 9, PINK)


def kitten():
    # tail curling around the right side, drawn first (behind body):
    # a dark outline stroke with the ginger fill centred on it
    tail = _bezier((700, 800), (830, 800), (845, 660), 20)
    tail += _bezier((845, 660), (855, 560), (792, 542), 20)
    thick_line(tail, 46, FUR_DARK)
    thick_line(tail, 34, FUR)
    circle(792, 542, 17, FUR)

    # body: sitting torso
    ellipse(512, 700, 205, 185, FUR)
    # white chest patch
    ellipse(512, 720, 130, 140, CHEST)
    # belly stripes
    for dx in (-95, 95):
        arc(512 + dx, 700, 60, 90, -70, 70, 12, FUR_DARK)

    # front legs + paws: soft vertical ellipses, toe beans on top
    for dx in (-88, 88):
        ellipse(512 + dx, 748, 54, 96, FUR_LIGHT)
        ellipse(512 + dx, 830, 54, 28, FUR_LIGHT)
        # toe beans
        for bx in (-20, 0, 20):
            ellipse(512 + dx + bx, 840, 9, 7, PINK_DEEP)

    # ears (behind head): tall and upright, tilted slightly outward;
    # the base sits at cy=270 so the triangles rise well above the head
    ear(348, 270, mirror=False)
    ear(676, 270, mirror=True)

    # head: big and round, with fluffy cheek tufts
    ellipse(512, 430, 232, 208, FUR)
    poly([(300, 470), (272, 500), (302, 512)], FUR)   # left cheek tuft
    poly([(724, 470), (752, 500), (722, 512)], FUR)   # right cheek tuft
    poly([(300, 500), (278, 528), (304, 534)], FUR)
    poly([(724, 500), (746, 528), (720, 534)], FUR)
    # pale muzzle area, smaller so the face stays kitten-like
    ellipse(512, 516, 96, 62, FUR_LIGHT)
    ellipse(512, 534, 78, 46, CHEST)

    # forehead stripes
    for dx, tilt in ((-58, -18), (0, 0), (58, 18)):
        poly([(512 + dx - 12, 268), (512 + dx + 12, 268),
              (512 + dx + 12 + tilt, 318), (512 + dx - 12 + tilt, 318)], FUR_DARK)
    # cheek stripes
    for s in (-1, 1):
        poly([(512 + s * 150, 430), (512 + s * 196, 418),
              (512 + s * 200, 438), (512 + s * 154, 450)], FUR_DARK)
        poly([(512 + s * 158, 470), (512 + s * 200, 462),
              (512 + s * 202, 480), (512 + s * 160, 488)], FUR_DARK)

    # eyes, set a touch closer together than v1
    eye(432, 412)
    eye(592, 412)

    # blush
    ellipse(366, 498, 32, 19, BLUSH, alpha=0.55)
    ellipse(658, 498, 32, 19, BLUSH, alpha=0.55)

    # nose + one small "w" mouth tucked under it
    poly([(512, 502), (490, 486), (534, 486)], NOSE)
    circle(512, 493, 9, NOSE)
    arc(512, 508, 24, 17, 15, 165, 6, BROWN)
    arc(486, 522, 13, 11, 190, 350, 5, BROWN)
    arc(538, 522, 13, 11, 190, 350, 5, BROWN)

    # whiskers
    for s in (-1, 1):
        thick_line([(512 + s * 120, 500), (512 + s * 205, 478)], 4, BROWN)
        thick_line([(512 + s * 122, 522), (512 + s * 208, 522)], 4, BROWN)
        thick_line([(512 + s * 120, 544), (512 + s * 205, 566)], 4, BROWN)

    # little pink bow at the base of the left ear
    bx, by = 316, 300
    poly([(bx, by), (bx - 48, by - 24), (bx - 48, by + 24)], PINK_DEEP)
    poly([(bx, by), (bx + 48, by - 24), (bx + 48, by + 24)], PINK_DEEP)
    circle(bx, by, 12, PINK)
    # floating heart above the head, clear of the right ear
    heart(800, 128, 1.1, (242, 160, 168))


# ---------------------------------------------------------------- PNG output
def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png(path):
    """Downsample 2x -> 1024 and write a plain RGB PNG (filter 0 rows)."""
    raw = bytearray()
    raw.append(0)  # placeholder, replaced per row below
    rows = bytearray()
    for oy in range(OUT):
        rows.append(0)  # filter type 0
        y0 = (2 * oy) * W * 3
        y1 = (2 * oy + 1) * W * 3
        r0 = memoryview(buf)[y0:y0 + W * 3]
        r1 = memoryview(buf)[y1:y1 + W * 3]
        for ox in range(OUT):
            x = ox * 2 * 3
            rows.append((r0[x] + r0[x + 3] + r1[x] + r1[x + 3] + 2) // 4)
            rows.append((r0[x + 1] + r0[x + 4] + r1[x + 1] + r1[x + 4] + 2) // 4)
            rows.append((r0[x + 2] + r0[x + 5] + r1[x + 2] + r1[x + 5] + 2) // 4)
    ihdr = struct.pack(">IIBBBBB", OUT, OUT, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) +
           _chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + _chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    os.chmod(path, 0o644)
    return len(png)


def main():
    background()
    decorations()
    kitten()
    os.makedirs("/output", exist_ok=True)
    size = write_png("/output/entry.png")
    print(f"wrote /output/entry.png ({size} bytes)")
    assert size <= 1048576, "entry.png over the 1 MiB cap"


if __name__ == "__main__":
    main()
