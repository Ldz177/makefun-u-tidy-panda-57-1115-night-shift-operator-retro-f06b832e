#!/usr/bin/env python3
"""Night Shift Operator - retro-futuristic mission patch.

Pure-stdlib deterministic rasterizer: renders at 3x supersampling with
scanline polygon/circle fills, box-downsamples to 1024x1024, and writes
a PNG with a hand-rolled encoder (zlib + struct). No network, no deps.
"""
import math
import os
import struct
import zlib

SS = 3                 # supersampling factor
SIZE = 1024            # output size
W = SIZE * SS          # render size

# ---------------------------------------------------------------- palette
INK    = (10, 15, 36)      # near-black navy (card)
NAVY   = (16, 26, 58)      # patch field
NAVY2  = (23, 38, 78)      # lighter ray navy
TEAL   = (27, 127, 122)
TEAL_D = (18, 92, 96)
CREAM  = (244, 233, 208)
ORANGE = (232, 106, 44)
ORANGE_D = (190, 78, 30)
MUSTARD = (242, 177, 52)
RED    = (214, 69, 51)
GRID   = (22, 34, 66)

# ---------------------------------------------------------------- framebuffer
buf = [bytearray(W * 3) for _ in range(W)]


def _span(y, x0, x1, col):
    if y < 0 or y >= W:
        return
    if x0 < 0:
        x0 = 0
    if x1 > W:
        x1 = W
    if x1 <= x0:
        return
    row = buf[y]
    row[x0 * 3:x1 * 3] = bytes(col) * (x1 - x0)


def fill_rect(x, y, w, h, col):
    """Axis-aligned rect in output coordinates."""
    x0, y0 = int(round(x * SS)), int(round(y * SS))
    x1, y1 = int(round((x + w) * SS)), int(round((y + h) * SS))
    for yy in range(y0, y1):
        _span(yy, x0, x1, col)


def fill_circle(cx, cy, r, col):
    cx, cy, r = cx * SS, cy * SS, r * SS
    y0, y1 = int(math.floor(cy - r)), int(math.ceil(cy + r))
    for yy in range(y0, y1 + 1):
        dy = yy + 0.5 - cy
        if abs(dy) >= r:
            continue
        dx = math.sqrt(r * r - dy * dy)
        _span(yy, int(math.floor(cx - dx)), int(math.ceil(cx + dx)), col)


def fill_ellipse(cx, cy, rx, ry, col):
    cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
    y0, y1 = int(math.floor(cy - ry)), int(math.ceil(cy + ry))
    for yy in range(y0, y1 + 1):
        dy = (yy + 0.5 - cy) / ry
        if abs(dy) >= 1:
            continue
        dx = rx * math.sqrt(1 - dy * dy)
        _span(yy, int(math.floor(cx - dx)), int(math.ceil(cx + dx)), col)


def fill_polygon(pts, col):
    """Scanline polygon fill; pts in output coordinates."""
    p = [(x * SS, y * SS) for x, y in pts]
    ys = [q[1] for q in p]
    y0, y1 = int(math.floor(min(ys))), int(math.ceil(max(ys)))
    n = len(p)
    for yy in range(y0, y1 + 1):
        yc = yy + 0.5
        xs = []
        for i in range(n):
            x1, y1v = p[i]
            x2, y2v = p[(i + 1) % n]
            if (y1v <= yc < y2v) or (y2v <= yc < y1v):
                xs.append(x1 + (yc - y1v) * (x2 - x1) / (y2v - y1v))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(yy, int(math.floor(xs[i])), int(math.ceil(xs[i + 1])), col)


def thick_line(x1, y1, x2, y2, width, col, round_caps=True):
    dx, dy = x2 - x1, y2 - y1
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * width / 2, dx / ln * width / 2
    fill_polygon([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                  (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], col)
    if round_caps:
        fill_circle(x1, y1, width / 2, col)
        fill_circle(x2, y2, width / 2, col)


def arc_band(cx, cy, r_out, r_in, a0, a1, col, steps=None):
    if steps is None:
        steps = max(8, int(abs(a1 - a0) * r_out / 4))
    pts = []
    for i in range(steps + 1):
        a = a0 + (a1 - a0) * i / steps
        pts.append((cx + r_out * math.cos(a), cy + r_out * math.sin(a)))
    for i in range(steps, -1, -1):
        a = a0 + (a1 - a0) * i / steps
        pts.append((cx + r_in * math.cos(a), cy + r_in * math.sin(a)))
    fill_polygon(pts, col)


def rounded_rect(x, y, w, h, r, col):
    fill_rect(x + r, y, w - 2 * r, h, col)
    fill_rect(x, y + r, w, h - 2 * r, col)
    for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                   (x + r, y + h - r), (x + w - r, y + h - r)):
        fill_circle(cx, cy, r, col)


def star(cx, cy, r_out, r_in, col, rot=-math.pi / 2, points=5):
    pts = []
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = rot + i * math.pi / points
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    fill_polygon(pts, col)


def sparkle(cx, cy, r, col):
    """Four-point retro sparkle."""
    pts = []
    for i in range(8):
        rad = r if i % 2 == 0 else r * 0.22
        a = -math.pi / 2 + i * math.pi / 4
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    fill_polygon(pts, col)


def crescent(cx, cy, r, col, bite_dx, bite_dy, bite_r):
    pts = []
    steps = 72
    for i in range(steps + 1):          # outer arc, full circle
        a = 2 * math.pi * i / steps
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    # subtract bite circle by overpainting is wrong over rays; build the
    # crescent as outer arc clipped where inside bite + bite arc back.
    outer = []
    for i in range(steps + 1):
        a = 2 * math.pi * i / steps
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        if math.hypot(x - (cx + bite_dx), y - (cy + bite_dy)) >= bite_r:
            outer.append((x, y))
    if len(outer) < 3:
        fill_circle(cx, cy, r, col)
        return
    # bite arc between the two intersection neighbourhoods
    a_start = math.atan2(outer[0][1] - (cy + bite_dy), outer[0][0] - (cx + bite_dx))
    a_end = math.atan2(outer[-1][1] - (cy + bite_dy), outer[-1][0] - (cx + bite_dx))
    # walk the short way through the side facing the crescent centre
    mid = math.atan2(cy - (cy + bite_dy), cx - (cx + bite_dx))
    # normalise sweep a_end -> a_start passing through mid
    def norm(a):
        while a < 0:
            a += 2 * math.pi
        while a >= 2 * math.pi:
            a -= 2 * math.pi
        return a
    sweep_ccw = norm(a_start - a_end)
    if abs(norm(mid - a_end)) > sweep_ccw:
        sweep = sweep_ccw - 2 * math.pi
    else:
        sweep = sweep_ccw
    bite = []
    for i in range(1, steps):
        a = a_end + sweep * i / steps
        bite.append((cx + bite_dx + bite_r * math.cos(a),
                     cy + bite_dy + bite_r * math.sin(a)))
    fill_polygon(outer + bite, col)


# ---------------------------------------------------------------- 5x7 font
FONT = {
    'A': ".###./#...#/#...#/#####/#...#/#...#/#...#",
    'B': "####./#...#/#...#/####./#...#/#...#/####.",
    'C': ".####/#..../#..../#..../#..../#..../.####",
    'D': "####./#...#/#...#/#...#/#...#/#...#/####.",
    'E': "#####/#..../#..../####./#..../#..../#####",
    'F': "#####/#..../#..../####./#..../#..../#....",
    'G': ".####/#..../#..../#.###/#...#/#...#/.###.",
    'H': "#...#/#...#/#...#/#####/#...#/#...#/#...#",
    'I': "#####/..#../..#../..#../..#../..#../#####",
    'J': "..###/...#./...#./...#./...#./#..#./.##..",
    'K': "#...#/#..#./#.#../##.../#.#../#..#./#...#",
    'L': "#..../#..../#..../#..../#..../#..../#####",
    'M': "#...#/##.##/#.#.#/#.#.#/#...#/#...#/#...#",
    # N/R diagonals are 2px-thick bands: single corner-touching pixels
    # break into stray steps (N reads as F) once rotated on the arc.
    'N': "#...#/##..#/###.#/#.###/#...#/#...#/#...#",
    'O': ".###./#...#/#...#/#...#/#...#/#...#/.###.",
    'P': "####./#...#/#...#/####./#..../#..../#....",
    'Q': ".###./#...#/#...#/#...#/#.#.#/#..#./.##.#",
    'R': "####./#...#/#...#/####./##.#./#.##./#...#",
    'S': ".####/#..../#..../.###./....#/....#/####.",
    'T': "#####/..#../..#../..#../..#../..#../..#..",
    'U': "#...#/#...#/#...#/#...#/#...#/#...#/.###.",
    'V': "#...#/#...#/#...#/#...#/#...#/.#.#./..#..",
    'W': "#...#/#...#/#...#/#.#.#/#.#.#/##.##/#...#",
    'X': "#...#/.#.#./..#../..#../..#../.#.#./#...#",
    'Y': "#...#/#...#/.#.#./..#../..#../..#../..#..",
    'Z': "#####/....#/...#./..#../.#.../#..../#####",
    '0': ".###./#..##/#.#.#/##..#/#...#/#...#/.###.",
    '1': "..#../.##../..#../..#../..#../..#../#####",
    '2': ".###./#...#/....#/...#./..#../.#.../#####",
    '3': "#####/...#./..#../...#./....#/#...#/.###.",
    '4': "...#./..##./.#.#./#..#/#####/...#./...#.",
    '5': "#####/#..../####./....#/....#/#...#/.###.",
    '6': ".###./#..../#..../####./#...#/#...#/.###.",
    '7': "#####/....#/...#./..#../..#../..#../..#..",
    '8': ".###./#...#/#...#/.###./#...#/#...#/.###.",
    '9': ".###./#...#/#...#/.####/....#/....#/.###.",
    ':': "...../..#../..#../...../..#../..#../.....",
    '-': "...../...../...../#####/...../...../.....",
    '.': "...../...../...../...../...../.##../.##..",
    ' ': "...../...../...../...../...../...../.....",
}


def draw_glyph(ch, ox, oy, right, down, cell, col, grow=0.06):
    """Draw one glyph; (ox,oy) is top-left, right/down are unit vectors."""
    rows = FONT[ch].split('/')
    g = cell * grow
    for ry, row in enumerate(rows):
        for rx, px in enumerate(row):
            if px != '#':
                continue
            x0, y0 = rx * cell - g, ry * cell - g
            x1, y1 = (rx + 1) * cell + g, (ry + 1) * cell + g
            pts = []
            for lx, ly in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                pts.append((ox + right[0] * lx + down[0] * ly,
                            oy + right[1] * lx + down[1] * ly))
            fill_polygon(pts, col)


def text_width(text, cell, tracking):
    return len(text) * (5 * cell + tracking) - tracking


def draw_text(text, cx, cy, cell, col, tracking=None):
    """Straight centred text."""
    if tracking is None:
        tracking = cell * 1.1
    w = text_width(text, cell, tracking)
    x = cx - w / 2
    y = cy - 7 * cell / 2
    for ch in text:
        draw_glyph(ch, x, y, (1, 0), (0, 1), cell, col)
        x += 5 * cell + tracking


# ------------------------------------------------------- vector stroke font
# Arc lettering only. Pixel-block glyphs rotated on an arc break into
# stray steps (N reads as H); these are true polylines in a unit box
# (x right, y down, centrelines inset so the stroke stays in the box),
# drawn as thick strokes with round caps/joins along the arc.
def _arc_pts(cx, cy, rx, ry, a0, a1, n=28):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * i / n),
             cy + ry * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


VECTOR_FONT = {
    # N: one continuous stroke, diagonal corner to corner.
    'N': [[(0.14, 0.92), (0.14, 0.08), (0.86, 0.92), (0.86, 0.08)]],
    'I': [[(0.24, 0.08), (0.76, 0.08)],
          [(0.50, 0.08), (0.50, 0.92)],
          [(0.24, 0.92), (0.76, 0.92)]],
    # G: open oval arc plus an inward spur bar at mid height.
    'G': [_arc_pts(0.50, 0.50, 0.36, 0.42, -1.05, -2 * math.pi + 0.45),
          [(0.54, 0.58), (0.84, 0.58), (0.84, 0.72)]],
    'H': [[(0.14, 0.08), (0.14, 0.92)],
          [(0.86, 0.08), (0.86, 0.92)],
          [(0.14, 0.50), (0.86, 0.50)]],
    'T': [[(0.10, 0.08), (0.90, 0.08)],
          [(0.50, 0.08), (0.50, 0.92)]],
    'S': [[(0.82, 0.18), (0.62, 0.08), (0.32, 0.08), (0.15, 0.24),
           (0.20, 0.40), (0.38, 0.48), (0.66, 0.55), (0.85, 0.66),
           (0.82, 0.84), (0.60, 0.92), (0.28, 0.92), (0.15, 0.82)]],
    'F': [[(0.86, 0.08), (0.14, 0.08), (0.14, 0.92)],
          [(0.14, 0.50), (0.72, 0.50)]],
    'O': [_arc_pts(0.50, 0.50, 0.36, 0.42, 0, 2 * math.pi)],
    # P/R share the bowl; R adds a diagonal leg from the bowl waist.
    'P': [[(0.14, 0.92), (0.14, 0.08), (0.60, 0.08), (0.84, 0.22),
           (0.84, 0.38), (0.60, 0.52), (0.14, 0.52)]],
    'E': [[(0.86, 0.08), (0.14, 0.08), (0.14, 0.92), (0.86, 0.92)],
          [(0.14, 0.50), (0.74, 0.50)]],
    'R': [[(0.14, 0.92), (0.14, 0.08), (0.60, 0.08), (0.84, 0.22),
           (0.84, 0.38), (0.60, 0.52), (0.14, 0.52)],
          [(0.52, 0.52), (0.86, 0.92)]],
    'A': [[(0.12, 0.92), (0.50, 0.08), (0.88, 0.92)],
          [(0.28, 0.64), (0.72, 0.64)]],
    ' ': [],
}

GLYPH_W, GLYPH_H, GLYPH_ADV, GLYPH_STROKE = 47.0, 72.0, 64.0, 12.5


def draw_arc_text(text, cx, cy, radius, col, top=True):
    step = GLYPH_ADV / radius
    total = step * (len(text) - 1)
    for i, ch in enumerate(text):
        if top:
            a = -math.pi / 2 - total / 2 + i * step
            right = (-math.sin(a), math.cos(a))
            down = (-math.cos(a), -math.sin(a))
        else:
            a = math.pi / 2 + total / 2 - i * step
            right = (math.sin(a), -math.cos(a))
            down = (math.cos(a), math.sin(a))
        gx = cx + radius * math.cos(a)      # glyph centre on the arc
        gy = cy + radius * math.sin(a)

        def place(px, py):
            lx, ly = (px - 0.5) * GLYPH_W, (py - 0.5) * GLYPH_H
            return (gx + right[0] * lx + down[0] * ly,
                    gy + right[1] * lx + down[1] * ly)

        for stroke in VECTOR_FONT[ch]:
            pts = [place(px, py) for px, py in stroke]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                thick_line(x1, y1, x2, y2, GLYPH_STROKE, col)


# ---------------------------------------------------------------- scene
CX, CY = 512.0, 512.0


def draw():
    # card background + faint blueprint grid
    fill_rect(0, 0, SIZE, SIZE, INK)
    for gx in range(64, SIZE, 64):
        fill_rect(gx, 0, 1.5, SIZE, GRID)
    for gy in range(64, SIZE, 64):
        fill_rect(0, gy, SIZE, 1.5, GRID)
    # registration marks
    for mx, my in ((44, 44), (980, 44), (44, 980), (980, 980)):
        thick_line(mx - 16, my, mx + 16, my, 3, TEAL_D, False)
        thick_line(mx, my - 16, mx, my + 16, 3, TEAL_D, False)

    # drop shadow, then patch body
    fill_circle(CX + 10, CY + 16, 446, (5, 7, 18))
    fill_circle(CX, CY, 446, ORANGE)                    # merrowed border
    # merrow stitch ticks around the border
    for i in range(120):
        a = 2 * math.pi * i / 120
        x1, y1 = CX + 444 * math.cos(a), CY + 444 * math.sin(a)
        x2, y2 = CX + 414 * math.cos(a + 0.045), CY + 414 * math.sin(a + 0.045)
        thick_line(x1, y1, x2, y2, 5, ORANGE_D, False)
    fill_circle(CX, CY, 412, CREAM)                     # cream pinstripe
    fill_circle(CX, CY, 404, NAVY)                      # lettering band
    # dashed stitch ring just inside the band
    for i in range(72):
        a0 = 2 * math.pi * i / 72
        arc_band(CX, CY, 398, 393, a0, a0 + 0.045, TEAL)

    # ---- inner scene disc
    fill_circle(CX, CY, 304, CREAM)
    fill_circle(CX, CY, 296, NAVY2)
    # mid-century sunburst rays
    for i in range(24):
        if i % 2:
            continue
        a0 = 2 * math.pi * i / 24
        arc_band(CX, 540, 296, 0.1, a0, a0 + 2 * math.pi / 24, NAVY)
    # re-clip rays to the disc: repaint band outside disc is impossible, so
    # rays were drawn as sectors from (CX,540); cover spill with lettering
    # band colour ring, then redraw disc edge.
    arc_band(CX, CY, 404, 304, 0, 2 * math.pi, NAVY, steps=180)
    for i in range(72):
        a0 = 2 * math.pi * i / 72
        arc_band(CX, CY, 398, 393, a0, a0 + 0.045, TEAL)
    arc_band(CX, CY, 304, 296, 0, 2 * math.pi, CREAM, steps=180)

    # halftone dots in the upper sky (deterministic screen-print texture)
    for row in range(9):
        for col_i in range(17):
            x = 268 + col_i * 30 + (15 if row % 2 else 0)
            y = 248 + row * 26
            if math.hypot(x - CX, y - CY) < 282 and y < 470:
                fill_circle(x, y, 3.2, TEAL_D)

    # stars + sparkles
    for sx, sy, sr in ((330, 320, 13), (700, 300, 16), (648, 392, 10),
                       (356, 428, 9), (742, 470, 11), (292, 540, 10)):
        sparkle(sx, sy, sr, CREAM)
    for sx, sy in ((420, 286), (586, 268), (760, 386), (268, 452),
                   (668, 540), (392, 372)):
        fill_circle(sx, sy, 4, MUSTARD)

    # crescent moon, upper left inside the disc
    crescent(336, 352, 52, MUSTARD, 24, -14, 46)

    # orbit ring (behind head, front arc redrawn later)
    orbit = []
    for i in range(97):
        a = 2 * math.pi * i / 96
        ex, ey = 268 * math.cos(a), 92 * math.sin(a)
        ca, sa = math.cos(-0.32), math.sin(-0.32)
        orbit.append((CX + ex * ca - ey * sa, 512 + ex * sa + ey * ca))
    for i in range(len(orbit) - 1):
        thick_line(orbit[i][0], orbit[i][1], orbit[i + 1][0], orbit[i + 1][1],
                   7, TEAL)

    # ---- shoulders / jacket (clipped visually by disc edge repaint below)
    jacket = [(CX - 196, 812), (CX - 168, 644), (CX - 84, 600),
              (CX + 84, 600), (CX + 168, 644), (CX + 196, 812)]
    fill_polygon(jacket, ORANGE)
    # jacket shading panels
    fill_polygon([(CX - 196, 812), (CX - 168, 644), (CX - 120, 616),
                  (CX - 118, 812)], ORANGE_D)
    fill_polygon([(CX + 196, 812), (CX + 168, 644), (CX + 120, 616),
                  (CX + 118, 812)], ORANGE_D)
    # collar + shirt
    # cream collar peeking either side of the chin
    fill_polygon([(CX - 96, 612), (CX - 40, 628), (CX - 64, 664),
                  (CX - 112, 640)], CREAM)
    fill_polygon([(CX + 96, 612), (CX + 40, 628), (CX + 64, 664),
                  (CX + 112, 640)], CREAM)
    # chest badge: tiny crescent patch
    fill_circle(CX - 112, 652, 25, NAVY)
    arc_band(CX - 112, 652, 25, 20, 0, 2 * math.pi, CREAM, steps=60)
    crescent(CX - 116, 652, 14, MUSTARD, 7, -4, 12)
    # name tag with shift time: cream plate fully on the jacket, clear of
    # collar (above) and banner (below); digits sized to fit inside it
    # (text width 5*(5*3.3+3)-3 = 94.5 < plate width 112).
    rounded_rect(CX + 44, 638, 112, 34, 8, CREAM)
    draw_text("03:00", CX + 100, 655, 3.3, NAVY, tracking=3)

    # ---- robot head
    hx, hy, hw, hh = CX - 148, 322, 296, 300
    rounded_rect(hx, hy, hw, hh, 74, CREAM)
    # ear / headset cups
    rounded_rect(hx - 34, 452, 52, 108, 20, ORANGE)
    rounded_rect(hx + hw - 18, 452, 52, 108, 20, ORANGE)
    fill_circle(hx - 8, 506, 13, NAVY)
    fill_circle(hx + hw + 8, 506, 13, NAVY)
    # headset band over the top
    arc_band(CX, 470, 172, 148, math.pi * 1.08, math.pi * 1.92, ORANGE,
             steps=64)
    # antenna with star beacon
    thick_line(CX, 330, CX, 262, 10, CREAM)
    star(CX, 238, 30, 13, MUSTARD)
    fill_circle(CX, 238, 7, RED)

    # visor
    rounded_rect(CX - 118, 398, 236, 118, 52, NAVY)
    # glowing eyes: two capsules + pupils
    rounded_rect(CX - 84, 434, 56, 38, 19, MUSTARD)
    rounded_rect(CX + 28, 434, 56, 38, 19, MUSTARD)
    fill_circle(CX - 56, 453, 9, NAVY)
    fill_circle(CX + 56, 453, 9, NAVY)
    # brow line
    thick_line(CX - 88, 424, CX + 88, 424, 7, TEAL)

    # mouth: audio equaliser grille (the operator's voice)
    for i, bh in enumerate((16, 30, 42, 30, 16)):
        bx = CX - 52 + i * 26
        rounded_rect(bx - 7, 578 - bh / 2, 14, bh, 7, TEAL)
    # cheek bolts
    fill_circle(CX - 104, 566, 9, ORANGE)
    fill_circle(CX + 104, 566, 9, ORANGE)
    # chin stripe
    thick_line(CX - 44, 606, CX + 44, 606, 8, ORANGE)

    # mic boom from right cup to mouth
    thick_line(hx + hw + 6, 548, CX + 118, 592, 11, NAVY)
    thick_line(CX + 118, 592, CX + 84, 584, 11, NAVY)
    fill_circle(CX + 76, 582, 15, RED)
    fill_circle(CX + 76, 582, 7, NAVY)

    # satellite riding the orbit ring, lower left (ring stays behind head)
    sx, sy = 309, 629
    fill_rect(sx - 38, sy - 11, 76, 22, MUSTARD)         # solar panels
    fill_rect(sx - 38, sy - 11, 20, 22, ORANGE)
    fill_rect(sx + 18, sy - 11, 20, 22, ORANGE)
    rounded_rect(sx - 15, sy - 17, 30, 34, 7, CREAM)     # bus
    fill_circle(sx, sy, 7, RED)

    # ---- ribbon banner across the lower disc
    # tails
    fill_polygon([(CX - 224, 696), (CX - 176, 682), (CX - 176, 736),
                  (CX - 224, 750), (CX - 202, 722)], TEAL_D)
    fill_polygon([(CX + 224, 696), (CX + 176, 682), (CX + 176, 736),
                  (CX + 224, 750), (CX + 202, 722)], TEAL_D)
    rounded_rect(CX - 188, 682, 376, 56, 10, TEAL)
    thick_line(CX - 188, 687, CX + 188, 687, 3, CREAM, False)
    thick_line(CX - 188, 733, CX + 188, 733, 3, CREAM, False)
    draw_text("SOLO WATCH", CX, 710, 5.2, CREAM, tracking=6)

    thick_line(CX, 742, CX, 806, 7, ORANGE_D, False)
    thick_line(CX - 118, 758, CX - 58, 758, 6, ORANGE_D, False)
    thick_line(CX + 58, 758, CX + 118, 758, 6, ORANGE_D, False)

    # repaint everything outside the inner disc (jacket/ribbon spill),
    # then the disc edge, lettering band stitch and arc lettering
    arc_band(CX, CY, 404, 304, 0, 2 * math.pi, NAVY, steps=180)
    for i in range(72):
        a0 = 2 * math.pi * i / 72
        arc_band(CX, CY, 398, 393, a0, a0 + 0.045, TEAL)
    arc_band(CX, CY, 304, 296, 0, 2 * math.pi, CREAM, steps=180)

    # Vector glyphs (47x72, stroke 12.5) centred on r=352 span
    # r=316..389 inside the 304..404 band, clear of both rings.
    draw_arc_text("NIGHT SHIFT", CX, CY, 352, CREAM, top=True)
    draw_arc_text("OPERATOR", CX, CY, 352, MUSTARD, top=False)
    # side stars in the lettering band
    star(CX - 352, CY, 26, 11, ORANGE)
    star(CX + 352, CY, 26, 11, ORANGE)


# ---------------------------------------------------------------- output
def downsample():
    rows = []
    for oy in range(SIZE):
        out = bytearray(SIZE * 3)
        src = [buf[oy * SS + k] for k in range(SS)]
        for ox in range(SIZE):
            base = ox * SS * 3
            for c in range(3):
                total = 0
                for r in src:
                    for k in range(SS):
                        total += r[base + k * 3 + c]
                out[ox * 3 + c] = total // (SS * SS)
        rows.append(bytes(out))
    return rows


def png_bytes(rows):
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    draw()
    data = png_bytes(downsample())
    for target in ("/output/entry.png", os.path.join("output", "entry.png")):
        try:
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            with open(target, "wb") as fh:
                fh.write(data)
            print("wrote", target, len(data), "bytes")
            return
        except OSError:
            continue
    raise SystemExit("could not write entry.png")


if __name__ == "__main__":
    main()
