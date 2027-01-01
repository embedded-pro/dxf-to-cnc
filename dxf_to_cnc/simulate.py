"""Checks G-code against the part. It reads the G-code text only, and shares no code with cam.py."""
import math
import re
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

ALLOWED = {"G0", "G1", "G2", "G3", "G4", "G17", "G21", "G54", "G90", "G94", "M3", "M5", "M9", "M2", "M30"}
MOTIONS = ("G0", "G1", "G2", "G3")
START = {"G17", "G21", "G54", "G90", "G94"}
RAPID_SPEED = 1000.0
GOUGE = 0.03


@dataclass
class Move:
    rapid: bool
    a: tuple
    b: tuple
    feed: float
    spindle: bool
    line: int = 0  # number in clean()


@dataclass
class Report:
    errors: list = field(default_factory=list)
    minutes: float = 0.0
    bounds: tuple = ()  # x0, x1, y0, y1, z0, z1
    spindle: bool = False
    moves: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


def clean(text):
    """The lines that go to the machine: no comments, no empty lines."""
    out = (re.sub(r"\([^()]*\)|;.*", "", x).strip().upper() for x in text.splitlines())
    return [x for x in out if x and x != "%"]


def _arc(a, b, i, j, clockwise):
    """Points on an arc in XY. Z changes evenly."""
    cx, cy = a[0] + i, a[1] + j
    radius = math.hypot(i, j)
    if radius < 1e-6 or abs(math.dist(b[:2], (cx, cy)) - radius) > 0.02:
        return None
    start = math.atan2(a[1] - cy, a[0] - cx)
    sweep = (math.atan2(b[1] - cy, b[0] - cx) - start) % (2 * math.pi)
    if sweep < 1e-6 or math.dist(a[:2], b[:2]) < 1e-6:
        sweep = 2 * math.pi
    elif clockwise:
        sweep = 2 * math.pi - sweep
    if clockwise:
        sweep = -sweep
    n = max(4, math.ceil(abs(sweep) / (2 * math.acos(max(0.0, 1 - 0.005 / max(radius, 0.01))))))
    out = [(cx + radius * math.cos(start + sweep * k / n), cy + radius * math.sin(start + sweep * k / n),
            a[2] + (b[2] - a[2]) * k / n) for k in range(1, n)]
    return [*out, b]


def parse(text):
    """Return a Report with the moves and every line that this tool does not allow."""
    r = Report()
    pos, feed, motion, on, seen, ended = (0.0, 0.0, None), 0.0, None, False, set(), False
    for n, line in enumerate(clean(text), 1):
        raw = line
        if ended:
            r.errors.append(f"Line {n}: there is text after the program end.")
            break
        if not re.fullmatch(r"(?:[A-Z][+-]?(?:\d+\.?\d*|\.\d+)\s*)+", line) or len(line) > 70:
            r.errors.append(f"Line {n}: cannot read '{raw[:40]}'.")
            break
        words = [(c, float(v)) for c, v in re.findall(r"([A-Z])([+-]?[\d.]+)", line)]
        codes = {f"{c}{v:g}" for c, v in words if c in "GM"}
        if codes - ALLOWED or {c for c, _ in words} - set("GMXYZFSPIJ"):
            r.errors.append(f"Line {n}: '{raw[:40]}' uses a command that this tool does not allow.")
            break
        seen |= codes
        d = {c: v for c, v in words if c not in "GM"}
        feed = d.get("F", feed)
        if "M3" in codes:
            on = r.spindle = True
        if codes & {"M5", "M2", "M30"}:
            on = False
        ended = bool(codes & {"M2", "M30"})
        motion = next((m for m in MOTIONS if m in codes), motion)
        if "G4" in codes or not d.keys() & set("XYZ"):
            continue
        if START - seen:
            r.errors.append(f"Line {n}: moves before units and mode are set.")
            break
        if motion is None or (motion != "G0" and feed <= 0):
            r.errors.append(f"Line {n}: a move without a type or feed.")
            break
        new = (d.get("X", pos[0]), d.get("Y", pos[1]), d.get("Z", pos[2]))
        if pos[2] is None:
            if "X" in d or "Y" in d or new[2] is None or new[2] < 2 or motion != "G0":
                r.errors.append(f"Line {n}: the first move must lift Z to a safe height.")
                break
            pos = (0.0, 0.0, new[2])
        points = [new]
        if motion in ("G2", "G3"):
            points = _arc(pos, new, d.get("I", 0.0), d.get("J", 0.0), motion == "G2")
            if points is None:
                r.errors.append(f"Line {n}: this arc has no clear centre. Use I and J.")
                break
        for p in points:
            r.moves.append(Move(motion == "G0", pos, p, feed, on, n))
            pos = p
    if not r.errors and (not ended or on or not r.moves):
        r.errors.append("The program does not stop the spindle and end.")
    if r.moves:
        ends = [m.b for m in r.moves]
        r.bounds = tuple(f(p[i] for p in ends) for i in range(3) for f in (min, max))
        r.minutes = sum(math.dist(m.a, m.b) / (RAPID_SPEED if m.rapid else m.feed) for m in r.moves)
    return r


def check_motion(text, safe=2.0):
    """Checks that need no drawing: the sender runs them on every file."""
    r = parse(text)
    for m in r.moves:
        flat = math.dist(m.a[:2], m.b[:2]) > 0
        if m.rapid and (m.b[2] < 0.5 or (flat and min(m.a[2], m.b[2]) < safe)):
            r.errors.append("A fast move goes too low.")
            break
    if any(min(m.a[2], m.b[2]) < 0 and not m.spindle for m in r.moves):
        r.errors.append("The cutter enters the plate with the spindle off.")
    return r


def check(text, part, thickness, cutter, through=0.3):
    """Full check of a cutting program against the drawing."""
    r = check_motion(text)
    if not r.ok:
        return r
    if r.bounds[4] < -(thickness + through) - 0.01:
        r.errors.append("The cutter goes too deep.")
    touched, full = set(), set()
    for m in r.moves:
        key = (*(round(v, 3) for v in m.a[:2]), *(round(v, 3) for v in m.b[:2]))
        if min(m.a[2], m.b[2]) < -1e-6:
            touched.add(key)
        if max(m.a[2], m.b[2]) <= -thickness:
            full.add(key)
    removed, cut_through = (_swept(k, cutter / 2) for k in (touched, full))
    if removed.intersection(part.buffer(-GOUGE)).area > 0.001:
        r.errors.append("The cutter cuts into the part.")
    x0, y0, x1, y1 = part.bounds
    e = 3 * cutter + 5
    stock = box(x0 - e, y0 - e, x1 + e, y1 + e)
    middle = part.representative_point()
    piece = next((g for g in _pieces(stock.difference(removed)) if g.contains(middle)), None)
    # Sharp corners stay round: allow what this cutter cannot reach.
    k = cutter / 2
    reach = part.buffer(k, quad_segs=32).buffer(-k, quad_segs=32).buffer(GOUGE)
    if piece is None or piece.difference(reach).area > 0.01:
        r.errors.append("Some material stays on the part that the cutter can reach.")
    if len([g for g in _pieces(stock.difference(cut_through)) if g.area > 1]) != 1:
        r.errors.append("A piece comes loose: it has no holding tabs.")
    return r


def check_air(text):
    r = check_motion(text)
    if r.moves and r.bounds[4] < 2:
        r.errors.append("The air cut goes too low.")
    if r.spindle:
        r.errors.append("The air cut starts the spindle.")
    return r


def check_drawing(text, part):
    """The pen must follow every edge of the part, never go below the paper and never use the spindle."""
    r = check_motion(text)
    if r.spindle or (r.moves and r.bounds[4] < 0):
        r.errors.append("The drawing starts the spindle or presses into the paper.")
    lines = [LineString([m.a[:2], m.b[:2]]) for m in r.moves if max(m.a[2], m.b[2]) <= 0 and m.a[:2] != m.b[:2]]
    drawn = unary_union(lines)
    if drawn.is_empty or drawn.hausdorff_distance(part.boundary) > 0.05:
        r.errors.append("The drawing is not the shape of the part.")
    return r


def track(report, cutter):
    """The moves with their times, for the viewers."""
    t, out = 0.0, []
    for m in report.moves:
        t += math.dist(m.a, m.b) / (RAPID_SPEED if m.rapid else m.feed)
        out.append([int(m.rapid), round(m.b[0], 2), round(m.b[1], 2), round(m.b[2], 2), round(t, 5)])
    return {"cutter": cutter, "moves": out}


def _swept(keys, radius):
    return unary_union([
        (LineString([k[:2], k[2:]]) if k[:2] != k[2:] else Point(k[:2])).buffer(radius, quad_segs=24) for k in keys
    ])


def _pieces(g):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"]
