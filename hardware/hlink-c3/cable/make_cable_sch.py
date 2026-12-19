#!/usr/bin/env python3
"""The hlink-c3 CN7 cable drawing of ../make_cable_drawing.py, as a KiCad 10 schematic.

P1 and P2 are symbols joined pin to pin by coloured wires, so KiCad's ERC and netlist check the 1:1 wiring, and the
length is the project text variable CABLE_LENGTH. The script writes hlink-c3_cn7_cable.kicad_sch (A4) and its
project, has KiCad load and re-save the sheet in its own format, runs ERC, checks the netlist, then plots one PDF per
length with kicad-cli:
    python make_cable_sch.py            150 mm and 100 mm
    python make_cable_sch.py 120        any other length

The sheet opens and edits in KiCad 10, but running the script again overwrites it.

KiCad keeps no drawing order between overlapping shapes (it sorts them when it saves), so every fill here is cut into
pieces that never overlap, and an outline that a later fill hides is clipped: the sheet looks the same whatever order
KiCad draws it in.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import uuid

LENGTHS = (150, 100)        # mm, wire exit to wire exit; the command line overrides this
DEFAULT_LENGTH = 150        # what KiCad shows when it opens the sheet
TOL = 5                     # mm, plus/minus
REV = 'A'
DATE = '2026-12-19'

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'hlink-c3_cn7_cable'
SCH = os.path.join(HERE, NAME + '.kicad_sch')
PRO = os.path.join(HERE, NAME + '.kicad_pro')
KICAD_CLI = shutil.which('kicad-cli') or r'C:\Program Files\KiCad\10.0\bin\kicad-cli.exe'
VAR = 'CABLE_LENGTH'
LIB = 'hlink-c3_cable'      # nickname of the two housing symbols; they live in the sheet only, no library file

GAUGE, WIRE_TYPE = 'AWG26', 'UL1007'
# pin, signal, colour name, fill. Deleting a row leaves that cavity empty in both housings.
WIRES = [
    (1, '12 V from the aircon', 'RED', '#e03020'),
    (2, 'UART, aircon RX / board TX (5 V)', 'GREEN', '#2fa548'),
    (3, 'Not used (spare wire)', 'PURPLE', '#9a3fc4'),
    (4, 'UART, aircon TX / board RX (5 V)', 'BLUE', '#1f6fe0'),
    (5, 'GND', 'BLACK', '#151515'),
    (6, 'H-Link control, to GND on the board', 'WHITE', '#ffffff'),
]
FILL = {w[0]: w[3] for w in WIRES}
PINS = range(1, 7)
# Fields of both housing symbols; the parts table reads them back as ${P1:...}.
HOUSING_FIELDS = [('Description', 'Housing, JST PA, 6 circuits, 2.0 mm pitch, white'),
                  ('Manufacturer', 'JST'), ('MPN', 'PAP-06V-S'), ('LCSC', 'C161867')]

# PAP-06V-S outline in mm, from the JST PA catalogue (pitch 2, A 10, B 14, 5.8 deep, 8 long).
# The smaller features are scaled off the catalogue drawing.
PITCH, FL_W, FL_D, H_LEN, FL_T = 2.0, 14.0, 5.8, 8.0, 0.76
BODY, LATCH, GROOVE = 6.25, 2.07, 3.55      # half widths: body, latch block, outer edge of the key grooves
FRONT, BACK, KEY = 0.33, 5.07, 1.2          # depths from the latch side: body front and back, groove floor
ROW = 3.7                                   # depth of the contact row


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


BLACK, WHITE = (0, 0, 0), (255, 255, 255)
C_HOUSING, C_LATCH, C_GROOVE, C_CAVITY, C_METAL, C_HOLE, C_RED, C_HEAD = map(rgb, (
    '#f4f4f1', '#b9b9b4', '#e2e2dd', '#d5d5d0', '#f7f7f7', '#222222', '#c00000', '#e8e8e8'))

# KiCad's default A4 drawing sheet: inner frame, and the top of its title block (which spans x 177 to 285).
FX0, FY0, FX1, FY1 = 12.0, 12.0, 285.0, 198.0
TBY = 166.0

# Overall view. The pins sit on KiCad's 1.27 mm grid: pitch 2 mm drawn as 5.08 mm, so k = 2.54.
K = 2.54
CY = 54.61                                  # centre row of the six wires
W1, W2 = 76.2, 220.98                       # wire ends: the symbol anchors and pins of P1 and P2
# KiCad ends a wire round, half its width past the pin. The housing starts S beyond the pin, so that end stays
# clear of the housing outline, and a square stub of wire colour fills the corners up to the housing.
WIRE_W, S = 1.15, 0.72
X1, X2 = W1 - S, W2 + S                     # wire exits, at the housings
M1, M2 = X1 - H_LEN * K, X2 + H_LEN * K     # mating faces
MID = (W1 + W2) / 2
TOP, BOT = CY - FL_W / 2 * K, CY + FL_W / 2 * K
EX1, EX2 = 2 * MID - 269.5, 269.5           # centres of the two mating face views
EPS = 1e-6


# ---------------------------------------------------------------- S-expressions
class T(str):
    """A bare token, written without quotes: yes, solid, left..."""


YES, NO = T('yes'), T('no')
_ns = uuid.UUID('6f1d1a52-7b0c-4c38-9a51-3c2f4e0b8d11')
_count = 0


def uid():
    """Deterministic uuids, so running the script again gives the same file."""
    global _count
    _count += 1
    return str(uuid.uuid5(_ns, '%s/%d' % (NAME, _count)))


def num(v):
    s = ('%.4f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def sx(node):
    if isinstance(node, list):
        return '(' + ' '.join([node[0]] + [sx(n) for n in node[1:]]) + ')'
    if isinstance(node, T):
        return node
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return num(node)
    return '"' + str(node).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def stroke(w, col=BLACK):
    """w None: no outline at all (KiCad reads a negative width as no stroke; 0 would be its default width)."""
    return ['stroke', ['width', -1 if w is None else w], ['type', T('solid')], ['color', *col, 1]]


def fill(col):
    return ['fill', ['type', T('none')]] if col is None else ['fill', ['type', T('color')], ['color', *col, 1]]


def effects(size, bold=False, col=BLACK, h=None, v=None):
    """h 'left' or 'right', v 'top' or 'bottom'; None centres."""
    font = ['font', ['size', size, size]]
    if bold:
        font += [['thickness', round(size / 5, 4)], ['bold', YES]]
    e = ['effects', font + [['color', *col, 1]]]
    just = [T(j) for j in (h, v) if j]
    return e + [['justify', *just]] if just else e


H_OF = {'start': 'left', 'middle': None, 'end': 'right'}


class Canvas:
    """Where primitives land: the sheet (page mm, items with uuids) or a symbol (mm from its anchor, y up)."""

    def __init__(self, origin=None):
        self.items, self.origin = [], origin

    def p(self, x, y):
        return (x, y) if self.origin is None else (x - self.origin[0], self.origin[1] - y)

    def add(self, item):
        if self.origin is None:
            item.append(['uuid', uid()])
        self.items.append(item)

    def rect(self, x1, y1, x2, y2, w, col=BLACK, fill_col=None):
        a, b = self.p(min(x1, x2), min(y1, y2)), self.p(max(x1, x2), max(y1, y2))
        self.add(['rectangle', ['start', *a], ['end', *b], stroke(w, col), fill(fill_col)])

    def poly(self, pts, w, col=BLACK, fill_col=None, closed=False):
        pts = list(pts) + ([pts[0]] if closed else [])
        item = ['polyline', ['pts'] + [['xy', *self.p(*q)] for q in pts], stroke(w, col)]
        if fill_col is not None or len(pts) > 2 or self.origin is not None:
            item.append(fill(fill_col))
        self.add(item)

    def line(self, x1, y1, x2, y2, w, col=BLACK):
        self.poly([(x1, y1), (x2, y2)], w, col)

    def circle(self, cx, cy, r, w, col=BLACK, fill_col=None):
        self.add(['circle', ['center', *self.p(cx, cy)], ['radius', r], stroke(w, col), fill(fill_col)])

    def text(self, x, y, s, size, anchor='middle', v='bottom', bold=False, col=BLACK, angle=0):
        """v 'bottom' puts the baseline on y, 'top' the top of the first line, None the middle."""
        item = ['text', s]
        if self.origin is None:
            item.append(['exclude_from_sim', NO])
        self.add(item + [['at', *self.p(x, y), angle], effects(size, bold, col, H_OF[anchor], v)])


# ---------------------------------------------------------------- painter
def overlaps(a, b):
    return a[0] < b[2] - EPS and a[2] > b[0] + EPS and a[1] < b[3] - EPS and a[3] > b[1] + EPS


def rect_minus(r, holes):
    """Rectangle r less the union of the hole rectangles, as rectangles inside that region.

    The region is cut twice, in rows and in columns, and both sets are returned. They overlap, but in the one colour
    of r, so the order does not matter, and each cut covers the seams the other leaves where its pieces meet.
    """
    holes = [h for h in holes if overlaps(h, r)]
    if not holes:
        return [r]
    x0, y0, x1, y1 = r
    xs = sorted({round(min(max(v, x0), x1), 6) for h in holes for v in (h[0], h[2])} | {x0, x1})
    ys = sorted({round(min(max(v, y0), y1), 6) for h in holes for v in (h[1], h[3])} | {y0, y1})

    def free(xa, xb, ya, yb):
        cx, cy = (xa + xb) / 2, (ya + yb) / 2
        return not any(h[0] < cx < h[2] and h[1] < cy < h[3] for h in holes)

    def sweep(us, vs, cell):
        """Free cells joined into runs along u within each band of v, then runs of the same span stacked along v."""
        runs = []
        for va, vb in zip(vs, vs[1:]):
            run = None
            for ua, ub in zip(us, us[1:]):
                if vb - va > EPS and ub - ua > EPS and cell(ua, ub, va, vb):
                    if run:
                        run[1] = ub
                    else:
                        run = [ua, ub, va, vb]
                        runs.append(run)
                else:
                    run = None
        stacked = []
        for ua, ub, va, vb in runs:
            for m in stacked:
                if abs(m[0] - ua) < EPS and abs(m[1] - ub) < EPS and abs(m[3] - va) < EPS:
                    m[3] = vb
                    break
            else:
                stacked.append([ua, ub, va, vb])
        return stacked

    rows = [(xa, ya, xb, yb) for xa, xb, ya, yb in sweep(xs, ys, free)]
    cols = [(xa, ya, xb, yb) for ya, yb, xa, xb in sweep(ys, xs, lambda ya, yb, xa, xb: free(xa, xb, ya, yb))]
    return rows + [c for c in cols if c not in rows]


def arc(cx, cy, r, a0, a1, n=24):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def subtract(segs, a, b):
    out = []
    for s, e in segs:
        if b <= s + EPS or a >= e - EPS:
            out.append((s, e))
            continue
        if a > s + EPS:
            out.append((s, a))
        if b < e - EPS:
            out.append((b, e))
    return out


class Scene:
    """Shapes in drawing order, as SVG would paint them; flush() writes them to a canvas without overlapping fills."""

    def __init__(self):
        self.shapes = []

    def rect(self, x1, y1, x2, y2, fill_col, w):
        self.shapes.append(('rect', (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)), fill_col, w))

    def circle(self, cx, cy, r, fill_col, w):
        self.shapes.append(('circle', (cx, cy, r), fill_col, w))

    def poly(self, pts, fill_col, w):
        self.shapes.append(('poly', list(pts), fill_col, w))

    def flush(self, cv):
        for i, (kind, g, fc, w) in enumerate(self.shapes):
            later = [s for s in self.shapes[i + 1:] if s[2] is not None]
            rects = [s[1] for s in later if s[0] == 'rect']
            discs = [s[1] for s in later if s[0] == 'circle']
            assert not any(s[0] == 'poly' for s in later), 'a filled polygon must come last'
            if kind == 'rect':
                if fc is not None:
                    for piece in rect_minus(g, rects):
                        inside = [c for c in discs if overlaps((c[0] - c[2], c[1] - c[2], c[0] + c[2], c[1] + c[2]), piece)]
                        assert len(inside) <= 1, 'one circle per piece'
                        self.fill_piece(cv, piece, fc, inside[0] if inside else None)
                if w is not None:
                    self.outline(cv, g, w, rects)
            elif kind == 'circle':
                assert not any(overlaps(r, (g[0] - g[2], g[1] - g[2], g[0] + g[2], g[1] + g[2])) for r in rects)
                if fc is not None:
                    cv.circle(*g, None, fc, fc)
                if w is not None:
                    cv.circle(*g, w)
            else:
                if fc is not None:
                    cv.poly(g, None, fc, fc, closed=True)
                if w is not None:
                    cv.poly(g, w, closed=True)

    @staticmethod
    def fill_piece(cv, piece, fc, disc):
        x0, y0, x1, y1 = piece
        if disc is None:
            cv.rect(x0, y0, x1, y1, None, fc, fc)
            return
        cx, cy, r = disc
        assert x0 < cx - r and cx + r < x1 and y0 <= cy - r and cy + r <= y1, 'the circle must lie inside the piece'
        # The piece less the circle, as two polygons that overlap away from it (one colour, so no seam):
        # all of it but the left half circle and the band right of the circle, then the right half less the circle.
        cv.poly([(x0, y0), (x1, y0), (x1, cy - r)] + arc(cx, cy, r, 1.5 * math.pi, 0.5 * math.pi)
                + [(x1, cy + r), (x1, y1), (x0, y1)], None, fc, fc, True)
        cv.poly([(cx, y0), (x1, y0), (x1, y1), (cx, y1)] + arc(cx, cy, r, 0.5 * math.pi, -0.5 * math.pi),
                None, fc, fc, True)

    @staticmethod
    def outline(cv, g, w, rects):
        x0, y0, x1, y1 = g
        edges, clipped = [], False
        for horizontal, at, span in ((True, y0, (x0, x1)), (True, y1, (x0, x1)), (False, x0, (y0, y1)),
                                     (False, x1, (y0, y1))):
            segs = [span]
            for r in rects:     # a later fill hides the part of this edge that crosses its inside
                lo, hi, a, b = (r[1], r[3], r[0], r[2]) if horizontal else (r[0], r[2], r[1], r[3])
                if lo + EPS < at < hi - EPS:
                    segs = subtract(segs, a, b)
            clipped |= segs != [span]
            edges += [((a, at), (b, at)) if horizontal else ((at, a), (at, b)) for a, b in segs]
        if not clipped:
            cv.rect(x0, y0, x1, y1, w)
        else:
            for a, b in edges:
                cv.line(*a, *b, w)


# ---------------------------------------------------------------- housing views
def pin_x(n, view):
    """Position of circuit n along the housing with the latch up, 0 = centre.

    JST catalogue, PA housing: latch towards the viewer, wires up, mating end down -> No. 1 on the right.
    Tilted to look at the mating face, latch up, No. 1 stays right; from the wire side it is left.
    """
    x = (3.5 - n) * PITCH
    return x if view == 'mating' else -x


def end_view(sc, cx, cy, k, view, latch='up'):
    """Mating face or wire side of the housing. latch 'left' is the 'up' view turned 90 degrees CCW."""
    def p(x, d):
        u, v = x * k, (d - FL_D / 2) * k
        return (cx + u, cy + v) if latch == 'up' else (cx + v, cy - u)

    def box(x1, d1, x2, d2, col, w):
        sc.rect(*p(x1, d1), *p(x2, d2), col, w)

    box(-FL_W / 2, 0, FL_W / 2, FL_D, C_HOUSING, 0.25)
    if view == 'mating':
        sc.poly([p(x, d) for x, d in (
            (-BODY, FRONT), (-GROOVE, FRONT), (-GROOVE, KEY), (-LATCH, KEY), (-LATCH, FRONT), (LATCH, FRONT),
            (LATCH, KEY), (GROOVE, KEY), (GROOVE, FRONT), (BODY, FRONT), (BODY, BACK), (-BODY, BACK))],
            None, 0.25)                     # body, same colour as the outline under it: ink only
        box(-LATCH, FRONT, LATCH, KEY + 0.15, C_LATCH, 0.25)
        for n in PINS:
            x = pin_x(n, view)
            box(x - 0.5, ROW - 0.5, x + 0.5, ROW + 0.5, C_HOLE if n in FILL else WHITE, 0.15)
    else:
        box(-LATCH, 0, LATCH, KEY, C_LATCH, 0.25)
        for n in PINS:
            x = pin_x(n, view)
            box(x - 0.82, ROW - 1.1, x + 0.82, ROW + 1.1, C_CAVITY, 0.15)
            if n in FILL:
                sc.circle(*p(x, ROW), 0.65 * k, rgb(FILL[n]), 0.2)
    return {n: p(pin_x(n, view), ROW) for n in PINS}


def plan_view(sc, x_wire, cy, k, side, face):
    """Housing seen flat with pin 1 at the top. side: +1 mates to the right, -1 to the left.

    Pin 1 can only be at the top if the left housing shows its contact face and the right one its latch face.
    """
    assert (side, face) in ((-1, 'contact'), (1, 'latch')), 'this combination would put pin 1 at the bottom'

    def box(u1, v1, u2, v2, col, w):
        sc.rect(x_wire + side * u1 * k, cy + v1 * k, x_wire + side * u2 * k, cy + v2 * k, col, w)

    box(FL_T, -BODY, H_LEN, BODY, C_HOUSING, 0.25)
    box(0, -FL_W / 2, FL_T, FL_W / 2, C_HOUSING, 0.25)
    if face == 'latch':
        for s in (-1, 1):
            box(FL_T, s * LATCH, H_LEN, s * GROOVE, C_GROOVE, 0.18)
        box(0, -LATCH, H_LEN, LATCH, C_LATCH, 0.25)
        box(FL_T, -0.87, 3.94, 0.87, C_HOUSING, 0.25)
    else:
        for n in PINS:
            v = (n - 3.5) * PITCH
            box(2.2, v - 0.6, 4.65, v + 0.6, C_CAVITY, 0.15)
            if n in FILL:
                box(2.2, v - 0.3, 4.65, v + 0.3, C_METAL, 0.12)


def pin1_flag(cv, x, y, direction):
    """Solid triangle with its tip at x, y; direction is where the tip points."""
    d, w = 2.4, 1.1
    pts = {'right': [(x, y), (x - d, y - w), (x - d, y + w)], 'left': [(x, y), (x + d, y - w), (x + d, y + w)],
           'up': [(x, y), (x - w, y + d), (x + w, y + d)]}[direction]
    cv.poly(pts, None, C_RED, C_RED, closed=True)


# ---------------------------------------------------------------- symbols
SYMBOLS = {-1: 'PAP-06V-S_ContactSide', 1: 'PAP-06V-S_LatchSide'}


def font_only(size=1.27):
    return ['effects', ['font', ['size', size, size]]]


def housing_symbol(side):
    """PAP-06V-S plan view, S beyond its anchor and six pins at the wire ends; P1 (side -1) shows the contact face."""
    name = SYMBOLS[side]
    cv = Canvas(origin=(0.0, 0.0))
    sc = Scene()
    plan_view(sc, side * S, 0.0, K, side, 'contact' if side < 0 else 'latch')
    sc.flush(cv)
    mx = side * (S + H_LEN * K)
    for n in PINS:
        y = (n - 3.5) * PITCH * K
        cv.text(mx + side * 2.4, y, str(n), 1.6, v=None, bold=n == 1, col=C_RED if n == 1 else BLACK)
    pin1_flag(cv, mx + side * 4.2, -5 * K, 'right' if side < 0 else 'left')
    pins = [['pin', T('passive'), T('line'), ['at', 0, -(n - 3.5) * PITCH * K, 180 if side < 0 else 0],
             ['length', 0], ['name', '', font_only()], ['number', str(n), font_only()]] for n in PINS]
    props = [['property', key, val, ['at', 0, 0, 0], ['hide', YES], font_only()]
             for key, val in [('Reference', 'P'), ('Value', 'PAP-06V-S'), ('Footprint', ''), ('Datasheet', '')]
             + HOUSING_FIELDS]
    return ['symbol', '%s:%s' % (LIB, name), ['pin_numbers', ['hide', YES]], ['pin_names', ['offset', 0], ['hide', YES]],
            ['exclude_from_sim', NO], ['in_bom', YES], ['on_board', YES], *props,
            ['symbol', name + '_0_1', *cv.items], ['symbol', name + '_1_1', *pins], ['embedded_fonts', NO]]


def place_housing(ref, side, x, root):
    fields = [('Reference', ref), ('Value', 'PAP-06V-S'), ('Footprint', ''), ('Datasheet', '')] + HOUSING_FIELDS
    return ['symbol', ['lib_id', '%s:%s' % (LIB, SYMBOLS[side])], ['at', x, CY, 0], ['unit', 1], ['body_style', 1],
            ['exclude_from_sim', NO], ['in_bom', YES], ['on_board', YES], ['dnp', NO], ['uuid', uid()],
            *[['property', key, val, ['at', x, CY, 0], ['hide', YES], font_only()] for key, val in fields],
            *[['pin', str(n), ['uuid', uid()]] for n in PINS],
            ['instances', ['project', NAME, ['path', '/' + root, ['reference', ref], ['unit', 1]]]]]


# ---------------------------------------------------------------- drawing helpers
def hdim(cv, x1, x2, yf, yd, label, size):
    """Horizontal dimension at yd, extension lines starting from the feature at yf."""
    d = 1 if yd > yf else -1
    for x in (x1, x2):
        cv.line(x, yf + d * 0.8, x, yd + d * 1.5, 0.12)
    cv.line(x1, yd, x2, yd, 0.18)
    for x, s in ((x1, 1), (x2, -1)):
        cv.poly([(x, yd), (x + s * 3.2, yd - 0.64), (x + s * 3.2, yd + 0.64)], None, BLACK, BLACK, closed=True)
    cv.text((x1 + x2) / 2, yd - 1.2, label, size, bold=True)


def dot(cv, x, y):
    """A ring as thick as its radius: a stroke, so it shows on top of wires and fills."""
    cv.circle(x, y, 0.25, 0.5)


def balloon(cv, n, x, y, tx, ty):
    """Item number n at x, y, leader to a dot at tx, ty."""
    r = 2.6
    d = math.hypot(tx - x, ty - y)
    cv.line(x + (tx - x) / d * r, y + (ty - y) / d * r, tx, ty, 0.15)
    dot(cv, tx, ty)
    cv.circle(x, y, r, 0.25)
    cv.text(x, y, str(n), 1.75, v=None, bold=True)


def table(cv, x, y, widths, header, rows, rh=5.0, size=1.4, centre=()):
    """KiCad table; a cell may be ('swatch', fill, text): a colour swatch, drawn on the sheet, then the text."""
    cells = []
    for r, row in enumerate([header] + rows):
        yb = y + r * rh
        cx = x
        for c, (w, cell) in enumerate(zip(widths, row)):
            left = 1.2
            if isinstance(cell, tuple):
                cv.rect(cx + 1.6, yb + 1.2, cx + 7.6, yb + rh - 1.2, 0.15, BLACK, rgb(cell[1]))
                cell, left = cell[2], 9.2
            cells.append(['table_cell', cell, ['exclude_from_sim', NO], ['at', cx, yb, 0], ['size', w, rh],
                          ['margins', left, 0.6, 1.2, 0.6], ['span', 1, 1], fill(C_HEAD if r == 0 else None),
                          effects(size, r == 0, BLACK, None if c in centre else 'left'), ['uuid', uid()]])
            cx += w
    cv.items.append(['table', ['column_count', len(widths)], ['border', ['external', YES], ['header', YES], stroke(0.18)],
                     ['separators', ['rows', YES], ['cols', YES], stroke(0.18)], ['column_widths', *widths],
                     ['row_heights', *[rh] * (len(rows) + 1)], ['uuid', uid()], ['cells', *cells]])
    return y + (len(rows) + 1) * rh


# ---------------------------------------------------------------- the sheet
def draw():
    global _count
    _count = 0
    root = uid()
    cv = Canvas()
    length = '${%s}' % VAR

    # ---- overall view
    cv.text(MID, 18.5, 'Overall view, not to scale', 2.0, bold=True)
    cv.text(FX0 + 3, 18.5, 'P1: to the aircon, CN7 (H-Link)', 2.0, 'start', bold=True)
    cv.text(FX1 - 3, 18.5, 'P2: to the hlink-c3 board, J1', 2.0, 'end', bold=True)

    wires = []
    for n, _, colour, fill_hex in WIRES:
        y, col = CY + (n - 3.5) * PITCH * K, rgb(fill_hex)
        for e in (-1, 1):                   # black edges beside the wire, not under it: white needs them
            cv.line(X1, y + e * (WIRE_W / 2 + 0.075), X2, y + e * (WIRE_W / 2 + 0.075), 0.15)
        for xa, xb in ((X1, W1), (W2, X2)):
            cv.rect(xa, y - WIRE_W / 2, xb, y + WIRE_W / 2, None, col, col)
        wires.append(['wire', ['pts', ['xy', W1, y], ['xy', W2, y]], stroke(WIRE_W, col), ['uuid', uid()]])
        cv.text(MID, y - 1.2, colour, 1.5, bold=True)
    symbols = [place_housing('P1', -1, W1, root), place_housing('P2', 1, W2, root)]

    for mx, side, ex in ((M1, -1, EX1), (M2, 1, EX2)):
        sc = Scene()
        pos = end_view(sc, ex, CY, K, 'mating', 'left')
        sc.flush(cv)
        for n in PINS:
            y = CY + (n - 3.5) * PITCH * K
            assert abs(pos[n][1] - y) < 1e-6        # the end view lines up with the plan view
            cv.text(ex + FL_D / 2 * K + 2.4, y, str(n), 1.6, v=None, bold=n == 1, col=C_RED if n == 1 else BLACK)
        cv.text(ex - FL_D / 2 * K - 1.9, CY, 'LATCH', 1.45, v=None, bold=True, angle=90)
        pin1_flag(cv, ex + FL_D / 2 * K + 4.2, CY - 5 * K, 'left')
    cv.text(EX1, BOT + 5.0, 'P1 mating face', 1.55, bold=True)
    cv.text(EX2, BOT + 5.0, 'P2 mating face', 1.55, bold=True)
    cv.text(M1 + 1.5, BOT + 5.0, 'P1: contact side towards you,', 1.45, 'start')
    cv.text(M1 + 1.5, BOT + 8.2, 'latch on the far side', 1.45, 'start')
    cv.text(M2 - 1.5, BOT + 5.0, 'P2: latch side', 1.45, 'end')
    cv.text(M2 - 1.5, BOT + 8.2, 'towards you', 1.45, 'end')

    hdim(cv, X1, X2, TOP, 30.48, 'L = %s ±%d' % (length, TOL), 2.9)
    cv.text(MID, 33.7, 'wire length between the housings, housings not included', 1.45)
    hdim(cv, M1, M2, BOT, BOT + 13.0,
         '(@{%s+%g}) mating face to mating face, reference' % (length, 2 * H_LEN), 1.55)
    balloon(cv, 1, X2 + 12.0, 26.0, X2 + 12.0, TOP + 4.0)
    balloon(cv, 2, X1 - 12.0, 26.0, X1 - 3.4 * K, CY - 5 * K)
    balloon(cv, 3, X1 + 22.0, BOT + 6.5, X1 + 16.0, CY + 5 * K)

    # ---- pin 1 position
    ly = 94.5
    cv.line(FX0 + 0.075, ly - 5.0, FX1 - 0.075, ly - 5.0, 0.15)      # meets the frame, stroke inside it
    cv.text(15, ly, 'Pin 1 position: housing PAP-06V-S, latch up, same for P1 and P2', 1.75, 'start', bold=True)
    kd, dy = 2.6, ly + 19.0
    for x, view, cap, sub in ((34.0, 'mating', 'MATING FACE', 'looking into the contact openings'),
                              (83.0, 'wire', 'WIRE SIDE', 'looking at the wires entering')):
        sc = Scene()
        pos = end_view(sc, x, dy, kd, view)
        sc.flush(cv)
        edge = dy - FL_D / 2 * kd
        cv.text(x, edge - 2.2, 'LATCH', 1.5, bold=True)
        for n in PINS:
            cv.text(pos[n][0], dy + FL_D / 2 * kd + 3.4, str(n), 1.75, bold=n == 1, col=C_RED if n == 1 else BLACK)
        pin1_flag(cv, pos[1][0], dy + FL_D / 2 * kd + 4.2, 'up')
        cv.text(x, dy + FL_D / 2 * kd + 10.4, cap, 1.6, bold=True)
        cv.text(x, dy + FL_D / 2 * kd + 13.6, sub, 1.45)

    # ---- tables
    tx = 113.0
    cv.text(tx, ly, 'Wiring: straight 1:1, pin n to pin n', 1.8, 'start', bold=True)
    rows = [[str(n), str(n), sig, ('swatch', fill_hex, col), GAUGE, WIRE_TYPE] for n, sig, col, fill_hex in WIRES]
    yb = table(cv, tx, ly + 2.2, [19, 19, 60, 28, 18, 23],
               ['From P1 pin', 'To P2 pin', 'Signal', 'Colour', 'Gauge', 'Wire type'], rows, centre=(0, 1, 4, 5))
    cv.text(tx, yb + 5.4, 'Parts for one cable', 1.8, 'start', bold=True)
    n_w = len(WIRES)
    yb = table(cv, tx, yb + 7.6, [10, 10, 95, 30, 22],
               ['Item', 'Qty', 'Description', 'Manufacturer part', 'LCSC part'],
               [['1', '2', '${P1:Description}', '${P1:Manufacturer} ${P1:MPN}', '${P1:LCSC}'],
                ['2', str(2 * n_w), 'Crimp contact, tin-plated, AWG28 to AWG24', 'JST SPHD-002T-P0.5', 'C111516'],
                ['3', str(n_w), 'Wire, L = %s mm, stranded tinned copper, PVC, 300 V, 80 °C, colours above' % length,
                 '%s %s' % (WIRE_TYPE, GAUGE), 'cable service']], centre=(0, 1))
    assert yb < TBY - 3, 'the parts table runs into the title block'

    # ---- notes
    notes = [
        'The wiring table governs: pin n to pin n, not mirrored. This is the LCSC Cable pinout option '
        '"Pin 1 to Pin 1 (Key Down, Crossed)".',
        'In the overall view P1 is seen from its contact side and P2 from its latch side, so the wires run parallel. '
        'Laid with both latches up, the wires of a correct cable cross.',
        'L is the visible wire from housing to housing (wire exit to wire exit).',
        'Crimp with the JST tooling and settings for SPHD-002T-P0.5. Wire insulation diameter 0.9 to 1.5 mm. '
        'Workmanship: IPC/WHMA-A-620 Class 2.',
        'Use the JST parts listed. No substitute housing or contact without approval.',
        'Test 100%: continuity, shorts and pin order on all circuits. Conductor resistance 2 Ω max. '
        'Insulation resistance 10 MΩ min at 300 V DC.',
        'Loose wires: not twisted, no sleeve. Both ends are identical, so no label is needed.',
        'In use: 12 V DC, less than 0.5 A; signals 5 V.',
    ]
    ny = 143.0
    cv.line(FX0 + 0.075, ny - 4.6, 109.0, ny - 4.6, 0.15)
    cv.text(15, ny, 'Notes', 1.8, 'start', bold=True)
    size, pitch = 1.45, 1.45 * 1.62
    y = ny + 2.6
    for i, n in enumerate(notes, 1):
        lines = textwrap.wrap(n, 76)
        cv.text(15, y, '%d.' % i, size, 'start', 'top')
        cv.text(19.5, y, '\n'.join(lines), size, 'start', 'top')
        y += len(lines) * pitch + 0.9
    assert y < FY1 - 1, 'notes run off the sheet'

    title_block = ['title_block', ['title', 'hlink-c3 CN7 cable, %s mm' % length], ['date', DATE], ['rev', REV],
                   ['comment', 1, 'Length L = %s mm ±%d, wire exit to wire exit. Units: mm. Not to scale.' % (length, TOL)],
                   ['comment', 2, 'JST PA 6-pin to JST PA 6-pin, 6 wires, straight 1:1']]
    doc = ['kicad_sch', ['version', 20260306], ['generator', 'eeschema'], ['generator_version', '10.0'],
           ['uuid', root], ['paper', 'A4'], title_block,
           ['lib_symbols', housing_symbol(-1), housing_symbol(1)],
           *cv.items, *wires, *symbols,
           ['sheet_instances', ['path', '/', ['page', '1']]], ['embedded_fonts', NO]]
    return '\n'.join(['(kicad_sch'] + ['\t' + sx(item) for item in doc[1:]] + [')']) + '\n'


# ---------------------------------------------------------------- project, checks, plots
def write_project():
    """Keeps what KiCad has written to the project; sets the length variable and silences the library check."""
    pro = {'meta': {'filename': NAME + '.kicad_pro', 'version': 3}}
    if os.path.exists(PRO):
        with open(PRO, encoding='utf-8') as f:
            pro = json.load(f)
    pro.setdefault('text_variables', {})[VAR] = str(DEFAULT_LENGTH)
    # The housing symbols live in the sheet only: no library for ERC to compare them with.
    pro.setdefault('erc', {}).setdefault('rule_severities', {})['lib_symbol_issues'] = 'ignore'
    with open(PRO, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(pro, f, indent=2, ensure_ascii=False)
        f.write('\n')


def kicad(*args):
    r = subprocess.run([KICAD_CLI, *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        sys.exit('kicad-cli %s failed:\n%s%s' % (' '.join(args[:3]), r.stdout, r.stderr))
    return r.stdout


def check(tmp):
    """ERC clean, and every net is exactly pin n of P1 and pin n of P2."""
    erc = os.path.join(tmp, 'erc.json')
    kicad('sch', 'erc', '--severity-all', '--format', 'json', '-o', erc, SCH)
    with open(erc, encoding='utf-8') as f:
        found = [v for s in json.load(f)['sheets'] for v in s['violations']]
    for v in found:
        print('ERC %s: %s (%s)' % (v['severity'], v['description'], v['type']))
    net = os.path.join(tmp, 'cable.net')
    kicad('sch', 'export', 'netlist', '-o', net, SCH)
    with open(net, encoding='utf-8') as f:
        text = f.read()
    nets = [set(re.findall(r'\(node\s*\(ref "([^"]+)"\)\s*\(pin "([^"]+)"\)', body))
            for body in re.split(r'\(net\s*\(code', text)[1:]]
    wired = sorted(nets, key=lambda s: sorted(s))
    want = sorted(({('P1', str(n)), ('P2', str(n))} for n in FILL), key=lambda s: sorted(s))
    joined = [s for s in wired if len(s) > 1]
    if joined != want:
        sys.exit('netlist is not pin n to pin n: %s' % joined)
    print('ERC: %d violations; netlist: %d nets, each P1 pin n to P2 pin n' % (len(found), len(joined)))
    return not found


def main():
    lengths = [int(a) for a in sys.argv[1:]] or LENGTHS
    if not os.path.exists(KICAD_CLI):
        sys.exit('kicad-cli not found')
    write_project()
    with open(SCH, 'w', encoding='utf-8', newline='\n') as f:
        f.write(draw())
    kicad('sch', 'upgrade', '--force', SCH)     # KiCad loads the sheet and saves it in its own format
    print('wrote', os.path.basename(SCH), 'and', os.path.basename(PRO))
    with tempfile.TemporaryDirectory() as tmp:
        clean = check(tmp)
    for mm in lengths:
        pdf = os.path.join(HERE, '%s_%dmm.pdf' % (NAME, mm))
        kicad('sch', 'export', 'pdf', '--no-background-color', '--exclude-pdf-property-popups',
              '--define-var', '%s=%d' % (VAR, mm), '-o', pdf, SCH)
        print('wrote', os.path.basename(pdf))
    if not clean:
        sys.exit('ERC reported violations, see above')


if __name__ == '__main__':
    main()
