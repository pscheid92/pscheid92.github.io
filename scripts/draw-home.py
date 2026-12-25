#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""
Draw the pictures on the home page into src/assets/home/.

Every line is a marker stroke with a slight wobble, so a scene is a list of plain shapes in the
functions below: boxes, arrows, people. The wobble comes from a fixed seed, so running this again
without a change produces the same files. Another seed gives the same picture by a different hand.

The SVGs carry no colours, only classes. src/pages/index.astro gives them their day and night colours:

    (none)  a line               .paper  the page showing through     .solid   hair, beards, Patrick's jumper
    .blue   boxes, shirts        .sand   notes, Patrick's mug         .shade   stubble
    .dot    commits on a branch  .mark   a filled dot in line colour  .on      a line on something solid

Usage:  uv run scripts/draw-home.py
"""

import math
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / 'src' / 'assets' / 'home'

Point = tuple[float, float]


# ---------------------------------------------------------------------------
# Shapes as lists of points
# ---------------------------------------------------------------------------

def ellipse(cx: float, cy: float, rx: float, ry: float, start: float = 0, end: float = 360) -> list[Point]:
    turn = abs(end - start) / 360
    n = max(4, round(turn * min(32, max(10, math.tau * max(rx, ry) / 11))))
    angles = (math.radians(start + (end - start) * i / n) for i in range(n + 1))
    return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in angles]


def rounded(x: float, y: float, w: float, h: float, r: float) -> list[Point]:
    corners = ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180))
    return [p for cx, cy, a in corners for p in ellipse(cx, cy, r, r, a, a + 90)]


def curve(*p: Point) -> list[Point]:
    """A Bézier curve through its first and last point, with one or two control points between."""
    if len(p) == 3:
        a, b, c = p
        p = (a, tuple(u + (v - u) * 2 / 3 for u, v in zip(a, b)), tuple(u + (v - u) * 2 / 3 for u, v in zip(c, b)), c)
    n = min(20, max(5, round(sum(math.dist(a, b) for a, b in zip(p, p[1:])) / 12)))
    weights = [((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3) for t in (i / n for i in range(n + 1))]
    return [tuple(sum(w * q[k] for w, q in zip(ws, p)) for k in (0, 1)) for ws in weights]


# ---------------------------------------------------------------------------
# The pen
# ---------------------------------------------------------------------------

def number(value: int) -> str:
    """Tenths as the shortest SVG number: 5 -> .5, -10 -> -1."""
    text = f'{value / 10:.1f}'.removesuffix('.0')
    return text.replace('0.', '.', 1) if text.startswith(('0.', '-0.')) else text


def path_data(points: list[tuple[float, float, bool]], closed: bool) -> str:
    """Smooth path data through the middle of each step; points marked as corners stay sharp."""
    tenths = [(round(x * 10), round(y * 10), corner) for x, y, corner in points]
    at = tenths[0]
    parts = [f'M{number(at[0])} {number(at[1])}']

    def add(command: str, *targets: tuple[int, int]) -> None:
        nonlocal at
        text = ''
        for x, y in targets:
            for value in (x - at[0], y - at[1]):
                n = number(value)
                text += n if not text or n.startswith('-') else f' {n}'
        parts.append(command + text)
        at = targets[-1]

    for i in range(1, len(tenths)):
        x, y, corner = tenths[i]
        if i == len(tenths) - 1:
            add('l', (x, y))
        elif corner or tenths[i - 1][2] and tenths[i + 1][2]:
            add('l', (x, y))
        else:
            nx, ny, next_corner = tenths[i + 1]
            last = next_corner or i + 1 == len(tenths) - 1
            middle = (nx, ny) if last and i + 1 == len(tenths) - 1 else ((x + nx) // 2, (y + ny) // 2)
            add('q', (x, y), middle)
            if middle == (nx, ny):
                break
    return ''.join(parts) + ('z' if closed else '')


class Pen:
    def __init__(self, seed: int, width: float) -> None:
        self.random = random.Random(seed)
        self.width = width
        self.parts: list[str] = []
        self.lines: dict[tuple[str, float, str], list[str]] = {}

    # Lines of the same kind share one <path> until something is painted over them
    def _line(self, data: str, width: float, kind: str = '', dash: str = '') -> None:
        self.lines.setdefault((kind, round(width, 1), dash), []).append(data)

    def _flush(self) -> None:
        for (kind, width, dash), data in self.lines.items():
            attributes = (f' class="{kind}"' if kind else '') + (f' stroke-width="{width}"' if width != self.width else '')
            attributes += f' stroke-dasharray="{dash}"' if dash else ''
            self.parts.append(f'<path{attributes} d="{"".join(data)}"/>')
        self.lines = {}

    def _add(self, markup: str) -> None:
        self._flush()
        self.parts.append(markup)

    def _drift(self, length: float, amount: float):
        """How far the hand strays from the line, as a slow random function of the distance drawn."""
        count = int(length / 65) + 3
        knots = [self.random.gauss(0, amount) for _ in range(count)]

        def at(distance: float) -> float:
            x = distance / length * (count - 1.001) if length else 0
            i, f = int(x), x - int(x)
            f = f * f * (3 - 2 * f)
            return knots[i] * (1 - f) + knots[i + 1] * f

        return at

    def _by_hand(self, points: list[Point], amount: float, step: float = 32) -> list[tuple[float, float, bool]]:
        points = [p for i, p in enumerate(points) if i == 0 or math.dist(p, points[i - 1]) > .05]
        length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
        amount *= min(1, length / 90)
        dx, dy = self._drift(length, amount), self._drift(length, amount)

        def corner(i: int) -> bool:
            if not 0 < i < len(points) - 1:
                return True
            (ax, ay), (bx, by), (cx, cy) = points[i - 1:i + 2]
            turn = math.atan2(cy - by, cx - bx) - math.atan2(by - ay, bx - ax)
            return abs(math.remainder(turn, math.tau)) > math.radians(42)

        result, walked = [], 0.0
        for i, (a, b) in enumerate(zip(points, points[1:])):
            pieces = max(1, round(math.dist(a, b) / step))
            for k in range(pieces):
                t = k / pieces
                s = walked + math.dist(a, b) * t
                result.append((a[0] + (b[0] - a[0]) * t + dx(s), a[1] + (b[1] - a[1]) * t + dy(s), k == 0 and corner(i)))
            walked += math.dist(a, b)
        result.append((points[-1][0] + dx(walked), points[-1][1] + dy(walked), True))
        return result

    # --- lines and areas -----------------------------------------------------

    def line(self, points: list[Point], width: float | None = None, amount: float = .85, passes: int = 2,
             kind: str = '', dash: str = '') -> None:
        """A marker goes over most lines twice: once firmly, once lightly and not quite in the same place."""
        width = width or self.width
        if sum(math.dist(a, b) for a, b in zip(points, points[1:])) < 75:
            passes = 1
        for k in range(passes):
            self._line(path_data(self._by_hand(points, amount), False), width if k == 0 else width / 2, kind, dash)

    def area(self, points: list[Point], kind: str, offset: Point = (0, 0), amount: float = 0, outline: float = 0) -> None:
        data = path_data([(x + offset[0], y + offset[1], c) for x, y, c in self._by_hand(points, amount)], True)
        extra = f' stroke-width="{round(outline, 1)}"' if outline else ''
        self._add(f'<path class="{kind}{" edge" if outline else ""}"{extra} d="{data}"/>')

    def shape(self, points: list[Point], tint: str = '', offset: Point = (4, 4), paper: bool = True, **line) -> None:
        """An outline; its colour lies a little beside it, as if printed separately."""
        if paper:
            self.area(points, 'paper')
        if tint:
            self.area(points, tint, offset, .8)
        self.line([*points, points[0]], **line)

    def solid(self, *areas: list[Point], tubes: tuple[tuple[list[Point], float], ...] = ()) -> None:
        """Dark areas that touch count as one: a line runs around them, not between them."""
        shapes = [path_data(self._by_hand(a, .4), True) for a in areas]
        limbs = [(path_data(self._by_hand(p, 0), False), w) for p, w in tubes]
        edge = round(self.width * 1.3, 1)
        for data in shapes:
            self._line(data, edge)
        for data, w in limbs:
            self._line(data, w + edge)
        for data in shapes:
            self._add(f'<path class="solid" d="{data}"/>')
        for data, w in limbs:
            self._add(f'<path class="solid limb" stroke-width="{round(w, 1)}" d="{data}"/>')

    def tube(self, points: list[Point], width: float) -> None:
        """A bare arm or finger: a thick line with paper inside."""
        data = path_data(self._by_hand(points, 0), False)
        self._flush()
        self._line(data, width)
        self._add(f'<path class="paper limb" stroke-width="{round(width - 1.85 * self.width, 1)}" d="{data}"/>')

    def dots(self, points: list[Point], radius: float, kind: str = 'mark') -> None:
        self._add(''.join(f'<circle class="{kind}" cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}"/>' for x, y in points))

    def text(self, x: float, y: float, text: str, size: float) -> None:
        self._add(f'<text x="{x:g}" y="{y:g}" font-size="{size:g}">{text}</text>')

    def svg(self, width: float, height: float) -> str:
        self._flush()
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" stroke-width="{self.width:g}">{"".join(self.parts)}</svg>\n'

    # --- things --------------------------------------------------------------

    def arrow(self, *p: Point, head: float = 12) -> None:
        points = curve(*p) if len(p) > 2 else list(p)
        self.line(points)
        (x0, y0), (x1, y1) = points[-4 if len(points) > 4 else 0], points[-1]
        a = math.atan2(y1 - y0, x1 - x0)
        left, right = ((x1 + head * math.cos(a + d), y1 + head * math.sin(a + d)) for d in (2.6, -2.6))
        self.line([left, (x1, y1), right], passes=1, amount=.3)

    def box(self, x: float, y: float, w: float, h: float, label: str = '', tint: str = 'blue', size: float = 18.5, r: float = 11) -> None:
        self.shape(rounded(x, y, w, h, r), tint)
        if label:
            self.text(x + w / 2, y + h / 2 + size * .35, label, size)

    def database(self, x: float, y: float, w: float, h: float, label: str = '', size: float = 18, lid: float = 10) -> None:
        cx, rx = x + w / 2, w / 2
        self.shape([*ellipse(cx, y + lid, rx, lid, 180, 360), *ellipse(cx, y + h - lid, rx, lid, 0, 180)], 'blue')
        self.line(ellipse(cx, y + lid, rx, lid, 0, 180), passes=1)
        if label:
            self.text(cx, y + h / 2 + lid * .6 + size * .35, label, size)

    def commit(self, x: float, y: float, r: float, branch: bool = False) -> None:
        self.dots([(x, y)], r, 'dot' if branch else 'paper')
        self.line(ellipse(x, y, r, r, 0, 370), amount=.4, passes=1)

    def mug(self, x: float, y: float, k: float = 1, tint: str = 'paper', halo: bool = False) -> None:
        """Stands on y. The halo sets it off from something solid behind it."""
        def at(*p: Point) -> list[Point]:
            return [(x + a * k, y + b * k) for a, b in p]
        handle = at(*curve((9, -20), (23, -19), (9, -6)))
        cup = at((-11, -25), (-9, 0), (9, 0), (11, -25))
        if halo:
            for points in (handle, [*cup, cup[0]]):
                self._add(f'<path class="paper limb" stroke-width="{round(self.width * 2.7, 1)}" d="{path_data(self._by_hand(points, 0), False)}"/>')
        self.line(handle, passes=1, amount=.2)
        self.area(cup, tint)
        self.line([*cup, cup[0]], amount=.4)

    def laptop(self, x: float, y: float, k: float = 1, logo: bool = True) -> None:
        """Seen from behind, standing on y."""
        def at(*p: Point) -> list[Point]:
            return [(x + a * k, y + b * k) for a, b in p]
        self.shape(at((-37, 0), (-32, -50), (34, -50), (37, 0)), amount=.5)
        if logo:
            self.line(at(*ellipse(1, -26, 4.5, 4.5, 0, 365)), passes=1, amount=.2)
        self.shape(at((-46, 0), (46, 0), (44, 5), (-44, 5)), amount=.3)

    def bubble(self, x: float, y: float, w: float, h: float, tip: Point, at: float) -> None:
        self.shape(rounded(x, y, w, h, min(15, h / 2.2)))
        self.area([(at - 7, y + h - 3), (at + 7, y + h - 3), (at + 5, y + h), tip, (at - 5, y + h)], 'paper')
        self.line([(at - 7, y + h), tip, (at + 7, y + h)], passes=1, amount=.3)
        self.dots([(x + w / 2 + i * w * .2, y + h / 2) for i in (-1, 0, 1)], h * .085)

    def board(self, x: float, y: float, w: float, h: float, columns: tuple[int, ...], note: float) -> None:
        self.shape(rounded(x, y, w, h, 8))
        column = w / len(columns)
        for i, notes in enumerate(columns):
            left = x + i * column
            self.line([(left + 16, y + 26), (left + column * .62, y + 26)], passes=1)
            if i:
                self.line([(left, y + 16), (left, y + h - 16)], passes=1, width=self.width * .6)
            for j in range(notes):
                a, b = left + 15 + (j % 2) * (note + 9), y + 42 + (j // 2) * (note + 10) + (j % 2) * 2
                square = [(a, b), (a + note, b + 1), (a + note - 1, b + note), (a - 1, b + note - 1)]
                self.shape(square, 'sand', (1.5, 1.5), amount=.4, passes=1, width=self.width * .75)

    # --- people ----------------------------------------------------------------

    def head(self, at, k: float, look: float, hair: str, mouth: str, glasses: bool, beard: str) -> None:
        """look: -1 to the left, 1 to the right"""
        o = look * 5.2
        self.area(at(*ellipse(0, 0, 16.5, 19.5)), 'paper')
        if beard == 'stubble':
            jaw = [*ellipse(0, 0, 16, 19, 8, 172), *curve((-13, 4), (-9 + look * 4, 8.5), (look * 4, 8)),
                   *curve((look * 4, 8), (9 + look * 4, 8.5), (13, 4))]
            self.area(at(*jaw), 'shade')
        self.line(at(*ellipse(0, 0, 16.5, 19.5, -60, 312)), amount=.5, passes=1)
        if beard == 'full':
            self.solid(at(*ellipse(0, 0, 17, 21, 6, 174), (-10 + look * 3, 4), (look * 4 - 6, 5.5), (look * 4 + 6, 5.5), (10 + look * 3, 4)))

        if hair == 'patrick':
            self.solid(at((-17, 0), *curve((-18.5, -10), (-19, -27), (-3, -29)), *curve((-3, -29), (14, -34), (21, -23)),
                          *curve((21, -23), (20, -12), (17, -2)), *curve((14.5, -10), (5, -13), (-4, -14)), (-13, -10), (-15, -2)))
        if hair == 'short':
            self.solid(at(*ellipse(0, -3, 18, 19.5, 186, 354), *curve((17, -5), (9 + look * 4, -13), (look * 5 - 2, -10)),
                          *curve((look * 5 - 2, -10), (-11, -10), (-17, -3))))
        if hair == 'long':
            self.solid(at(*curve((-17, 8), (-20, -24), (3, -25)), *curve((3, -25), (20, -24), (17, 8)),
                          *curve((16, 2), (13, -9), (3 + look * 5, -15)), *curve((3 + look * 5, -15), (-10, -9), (-15, 4))))
        if hair == 'bun':
            cap = at(*ellipse(0, -3, 18, 19.5, 184, 356), *curve((17, -5), (4, -17), (-17, -4)))
            self.solid(at(*ellipse(-3 * look, -26, 8.5, 7.5)), cap)
        if hair == 'curly':
            curls = [ellipse(16.5 * math.cos(a), -5 + 17 * math.sin(a), 7.2, 7.2) for a in map(math.radians, range(190, 362, 28))]
            self.solid(*(at(*c) for c in curls), at(*ellipse(0, -14, 14, 7)))

        self.dots(at((o - 6, .5), (o + 6, .5)), 1.75 * k)
        if glasses:
            for e in (-6, 6):
                self.line(at(*ellipse(e + o, .5, 5.3, 5)), passes=1, amount=.15, width=max(1.5, 1.7 * k))
        lips = 'on' if beard == 'full' else ''
        if mouth == 'smile':
            self.line(at(*curve((o - 5, 9), (o, 14), (o + 5, 9))), passes=1, amount=.1, width=2 * k, kind=lips)
        if mouth == 'laugh':
            self.area(at(*curve((o - 5.5, 8.3), (o, 9.3), (o + 5.5, 8.3)), *curve((o + 5.5, 8.3), (o + 3, 16), (o, 15.5)),
                         *curve((o, 15.5), (o - 3, 16), (o - 5.5, 8.3))), 'mark')

    def neck(self, at) -> None:
        self.area(at((-8.5, 16), *curve((-9.5, 27), (0, 37), (9.5, 27)), (8.5, 16)), 'paper')
        self.line(at((-9, 17), (-10, 27)), passes=1, amount=.3)
        self.line(at((9, 17), (10, 27)), passes=1, amount=.3)
        self.line(at(*curve((-10, 27), (0, 38), (10, 27))), passes=1, amount=.4)

    def person(self, x: float, y: float, look: float, table: float, k: float, hair: str, shirt: str = '',
               mouth: str = 'smile', glasses: bool = False, beard: str = '') -> None:
        """Sits behind the table, with the head around (x, y)."""
        def at(*p: Point) -> list[Point]:
            return [(x + a * k, y + b * k) for a, b in p]
        down = (table - y) / k
        left = [*curve((-10, 27), (-34, 32), (-37, 62)), (-40, down)]
        right = [(40, down), *curve((37, 62), (34, 32), (10, 27))]
        if shirt == 'solid':
            self.solid(at(*left, *right))
        else:
            self.area(at(*left, *right), 'paper')
            if shirt:
                self.area(at(*left, *right), shirt, (3, 3), .7)
            self.line(at(*left))
            self.line(at(*right))
        if hair == 'long':
            for z in (-1, 1):
                self.solid(at((z * 9, -10), (z * 18, -8), *curve((z * 18, -8), (z * 19, 18), (z * 25, 40)), (z * 18, 44), (z * 11.5, 40)))
        self.neck(at)
        self.head(at, k, look, hair, mouth, glasses, beard)

    def patrick(self, x: float, y: float, look: float, table: float, k: float) -> None:
        self.person(x, y, look, table, k, 'patrick', 'solid', 'smile', True, 'stubble')

    def patrick_standing(self, x: float, y: float, table: float, k: float) -> None:
        """At the board: one hand points, the other holds his mug."""
        def at(*p: Point) -> list[Point]:
            return [(x + a * k, y + b * k) for a, b in p]
        down = (table - y) / k
        legs = at((-29, 146), (-31, down), (31, down), (29, 146))
        self.area(legs, 'paper')
        self.area(legs, 'blue', (3, 2), .8)
        self.line(legs[:2])
        self.line(legs[2:])

        # The pointing hand first, so that the sleeve ends in front of the bare arm
        self.tube(at((57, -80), (54.5, -94)), 7.4 * k)
        self.tube(at((69, -6), (61, -64)), 15.5 * k)
        self.shape(at(*ellipse(59.5, -73, 9, 9.6)), amount=.3, passes=1)

        body = at(*curve((-10, 27), (-33, 31), (-37, 60)), (-31, 108), (-32, 152), (32, 152), (31, 108), *curve((37, 60), (33, 31), (10, 27)))
        raised = at(*curve((26, 45), (62, 36), (69.5, -8)))
        upper = at(*curve((-28, 46), (-47, 80), (-46, 112)))
        gap = at((-42, 80), (-28, 80), (-28, 118), (-44, 118))
        self.solid(body, gap, tubes=((raised, 19 * k), (upper, 18.5 * k)))

        lower = at(*curve((-46, 113), (-30, 122), (-10, 113)))
        self._line(path_data(self._by_hand(lower, 0), False), 24 * k, 'on')
        self._add(f'<path class="solid limb" stroke-width="{round(18.5 * k, 1)}" d="{path_data(self._by_hand([*at((-46, 100)), *lower], 0), False)}"/>')
        self.mug(x + 8 * k, y + 117 * k, k * 1.05, 'sand', halo=True)
        self.shape(at(*ellipse(-1, 108, 7, 6.4)), amount=.3, passes=1)

        self.neck(at)
        self.head(at, k, .75, 'patrick', 'laugh', True, 'stubble')


# ---------------------------------------------------------------------------
# The scenes. Everybody sits at the same table: its top is the lower edge of each picture.
# ---------------------------------------------------------------------------

def system() -> str:
    """Left of the text: Patrick at his laptop. His commits run into his cluster, which serves this page."""
    pen, table = Pen(11, 3), 700
    pen.shape(rounded(110, 14, 190, 112, 10))
    pen.line([(111, 41), (299, 41)], passes=1)
    pen.dots([(125, 28), (137, 28), (149, 28)], 2.4)
    pen.line(ellipse(205, 62, 11, 11, 0, 368), passes=1, amount=.3)
    pen.line([(172, 86), (238, 86)], passes=1, width=4.4)
    pen.line([(156, 100), (254, 100)], passes=1, width=2.2)
    pen.line([(166, 111), (244, 111)], passes=1, width=2.2)
    pen.arrow((205, 133), (205, 198))

    frame = rounded(8, 164, 394, 316, 24)
    pen.line([*frame, frame[0]], passes=1, dash='10 11', amount=.5, width=2.6)
    pen.arrow((164, 258), (120, 304))
    pen.arrow((246, 258), (290, 304))
    pen.arrow((294, 370), (294, 396))
    pen.arrow((108, 398), (108, 372))
    pen.box(118, 204, 174, 52, 'Envoy Gateway')
    pen.box(30, 310, 156, 56, 'This site')
    pen.box(216, 310, 156, 56, 'Secretli')
    pen.box(44, 404, 128, 52, 'FluxCD')
    pen.database(226, 400, 136, 66, 'PostgreSQL')

    pen.arrow((108, 514), (108, 464))
    pen.line([*curve((278, 685), (182, 691), (110, 686), (108, 608)), (108, 470)])
    pen.line([*curve((125, 658), (98, 648), (66, 636), (66, 594)), *curve((66, 556), (66, 526), (107, 536), (108, 508))])
    for x, y, branch in ((224, 687, False), (167, 681, False), (125, 658, False), (108, 574, False), (108, 506, False),
                         (66, 594, True), (66, 556, True)):
        pen.commit(x, y, 8.5, branch)

    pen.patrick(332, 550, -.55, table, 1.32)
    pen.laptop(326, table - 5, 1.28)
    return pen.svg(410, table)


def team() -> str:
    """Right of the text: Patrick at the board, with his team at the table."""
    pen, table = Pen(11, 3), 700
    pen.board(90, 18, 360, 226, (3, 4, 2), 42)
    pen.patrick_standing(80, 354, table, 1.32)
    pen.bubble(290, 432, 88, 42, (320, 494), 328)
    pen.person(146, 566, -.35, table, 1.17, 'long', 'blue')
    pen.person(236, 556, -.6, table, 1.17, 'curly')
    pen.person(326, 561, -.7, table, 1.17, 'short', 'blue', beard='full')
    pen.person(414, 566, -.8, table, 1.17, 'bun', glasses=True)
    pen.laptop(240, table - 5, .98, logo=False)
    pen.mug(158, table - 1, 1.1)
    pen.mug(368, table - 1, 1.1)
    return pen.svg(464, table)


def both() -> str:
    """Above the text on narrow screens: the two scenes in one, without words, because they would be too small."""
    pen, table = Pen(5, 2.3), 262
    pen.arrow((78, 52), (78, 72))
    pen.arrow((62, 104), (42, 122))
    pen.arrow((94, 104), (114, 122))
    pen.box(48, 10, 60, 40, tint='', r=6)
    pen.line([(49, 20), (107, 20)], passes=1, width=1.8)
    pen.line([(64, 30), (92, 30)], passes=1)
    pen.line([(68, 39), (88, 39)], passes=1, width=1.8)
    pen.box(44, 76, 68, 27, r=7)
    pen.box(12, 126, 58, 30, r=7)
    pen.database(90, 124, 46, 36, lid=6)
    pen.line([*curve((92, 254), (40, 258), (40, 240), (40, 206)), (40, 170)])
    pen.arrow((40, 200), (40, 164), head=9)
    for x, y, branch in ((67, 254, False), (43.5, 239, False), (40, 212, True), (40, 188, True)):
        pen.commit(x, y, 5.4, branch)
    pen.patrick(122, 190, -.55, table, .86)
    pen.laptop(118, table - 3, .84)

    pen.board(226, 8, 150, 90, (2, 2), 21)
    pen.patrick_standing(202, 130, table, .83)
    pen.person(242, 197, -.35, table, .76, 'long', 'blue')
    pen.person(299, 191, -.6, table, .76, 'curly')
    pen.person(355, 196, -.7, table, .76, 'short', 'blue', beard='full')
    pen.mug(271, table - 1, .75)
    pen.mug(328, table - 1, .75)
    return pen.svg(390, table)


def mug() -> str:
    """Patrick's own mug, between the two scenes."""
    pen = Pen(8, 3)
    pen.line(curve((22, 40), (12, 28), (30, 20), (22, 6)), passes=1, width=2.2)
    pen.line(curve((34, 40), (24, 28), (42, 20), (34, 6)), passes=1, width=2.2)
    pen.mug(28, 84, 1.3, 'sand')
    return pen.svg(64, 85)


def table() -> str:
    """The table top, wide enough for any screen. The page crops it, so the lines need some air above and below."""
    pen, width = Pen(23, 3), 3840
    pen.area([(0, 6), (width, 6), (width, 26), (0, 26)], 'paper')
    for y in (6, 26):
        pen.line([(0, y), (width, y)], amount=1.1)
    return pen.svg(width, 32)


def leg() -> str:
    pen = Pen(4, 3)
    pen.line([(24, 0), (4, 130)])
    return pen.svg(28, 130)


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    for scene in (system, team, both, mug, table, leg):
        svg = scene()
        (OUT / f'{scene.__name__}.svg').write_text(svg)
        print(f'{scene.__name__}.svg  {len(svg) / 1024:.1f} KB')
