"""Turns a part into GRBL G-code. Each shape is one ramp down along its contour."""
import math
from dataclasses import dataclass, replace

from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

RAPID_Z = 1.0
AIR_LIFT = 10.0


class CamError(ValueError):
    pass


@dataclass(frozen=True)
class Job:
    thickness: float
    cutter: float = 2.0
    material: str = "mdf"
    feed: float = 400  # mm/min
    plunge: float = 100  # mm/min
    depth: float = 0.5  # mm per lap
    speed: int = 10000  # rpm
    through: float = 0.3  # into the scrap board
    safe: float = 5.0
    tab_width: float = 4.0
    tab_height: float = 1.5

    def __post_init__(self):
        for name in ("thickness", "cutter", "feed", "plunge", "depth", "speed", "safe", "tab_width", "tab_height"):
            v = getattr(self, name)
            if not (math.isfinite(v) and v > 0):
                raise CamError(f"{name.replace('_', ' ')} must be more than 0.")
        if not 0 <= self.through <= 1:
            raise CamError("The cut into the scrap board must be 0 to 1 mm.")
        if self.thickness > 20:
            raise CamError("The plate is thicker than 20 mm.")
        if self.depth > self.cutter / 2:
            raise CamError("The depth per lap is more than half the cutter diameter.")
        if self.safe < 2:
            raise CamError("The safe height is below 2 mm.")

    @property
    def bottom(self):
        return -(self.thickness + self.through)

    @property
    def tab_top(self):
        return -(self.thickness - min(self.tab_height, self.thickness / 2))


# Cautious starting values. No value is tested on a machine yet.
MATERIALS = {
    "mdf": dict(feed=400, plunge=100, depth=0.5, speed=10000, tab_height=1.5),
    "aluminium": dict(feed=180, plunge=30, depth=0.1, speed=10000, tab_height=1.0),
}


def job(material, thickness, cutter, **changes):
    if material not in MATERIALS:
        raise CamError(f"Unknown material '{material}'. Known: {', '.join(MATERIALS)}")
    base = Job(thickness=thickness, cutter=cutter, material=material, **MATERIALS[material])
    return replace(base, **{k: v for k, v in changes.items() if v is not None})


@dataclass(frozen=True)
class Path:
    name: str
    points: tuple  # closed, first point = last point
    tabs: tuple = ()  # distances along the path
    small: bool = False


def _inside(poly, d):
    return poly.buffer(-d, quad_segs=32).simplify(0.002)


def _ring(poly, clockwise):
    pts = list(orient(Polygon(poly.exterior), -1 if clockwise else 1).exterior.coords)
    return tuple((p[0], p[1]) for p in pts)


def _rotate_to_longest(points):
    """Start in the middle of the longest side: the ramp starts there, away from corners."""
    pts = points[:-1]
    i = max(range(len(pts)), key=lambda k: math.dist(pts[k], pts[(k + 1) % len(pts)]))
    a, b = pts[i], pts[(i + 1) % len(pts)]
    m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    return (m, *pts[i + 1:], *pts[:i + 1], m)


def _length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def _tabs(points, j):
    p = _length(points)
    n = max(3, min(8, round(p / 60)))
    if p / n < 2 * (j.tab_width + j.cutter):
        return None
    return tuple(p * (i + 0.5) / n for i in range(n))


def plan(part, j):
    """Return (paths, notes): holes from small to large, then the outline."""
    r = j.cutter / 2
    paths, notes = [], []
    holes = sorted((Polygon(h) for h in part.interiors), key=lambda h: h.area)
    for h in holes:
        c = h.centroid
        at = f"X {c.x:.2f} Y {c.y:.2f}"
        inner = _inside(h, r)
        if inner.is_empty or inner.geom_type != "Polygon":
            raise CamError(f"The {j.cutter:g} mm cutter does not fit in the opening at {at}.")
        left = h.difference(inner.buffer(r + 0.01, quad_segs=32)).area
        if left > 0.05:
            notes.append(f"Opening at {at}: the round cutter leaves its sharp corners round. File them, or change the drawing.")
        ring = _rotate_to_longest(_ring(inner, False))
        slug = _inside(h, 2 * r)
        tabs = None if slug.is_empty else _tabs(ring, j)
        if tabs is None and not slug.is_empty:
            rings, d = [], r + 0.8 * r
            while not (more := _inside(h, d)).is_empty:
                for g in getattr(more, "geoms", [more]):
                    rings.append(_ring(g, False))
                d += 0.8 * r
            paths += [Path(f"CLEAR OPENING AT {at.upper()}", q, small=True) for q in reversed(rings)]
        paths.append(Path(f"OPENING AT {at.upper()}", ring, tabs or (), h.area < 80))
    outer = Polygon(part.exterior)
    around = outer.buffer(r, quad_segs=32).simplify(0.002)
    if around.interiors or around.buffer(-r - 0.01, quad_segs=32).difference(outer).area > 0.05:
        notes.append("The outline has sharp inside corners. The round cutter leaves them round.")
    ring = _rotate_to_longest(_ring(around, True))
    tabs = _tabs(ring, j)
    if tabs is None:
        raise CamError("The part is too small for holding tabs. Use a smaller cutter or narrower tabs.")
    paths.append(Path("OUTLINE", ring, tabs))
    return paths, notes


def _at(points, marks, s):
    for i in range(len(points) - 1):
        if s <= marks[i + 1] or i == len(points) - 2:
            k = (s - marks[i]) / (marks[i + 1] - marks[i])
            a, b = points[i], points[i + 1]
            return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k


def _cut(path, j, lift):
    out = []
    pts = path.points
    marks = [0.0]
    for a, b in zip(pts, pts[1:]):
        marks.append(marks[-1] + math.dist(a, b))
    total, half = marks[-1], (j.tab_width + j.cutter) / 2
    edges = {t + s for t in path.tabs for s in (-half, half)}
    stops = sorted(set(marks) | edges)
    where = {s: _at(pts, marks, s) for s in stops}
    laps = math.ceil(-j.bottom / j.depth)
    feed = j.feed / 2 if path.small else j.feed
    out.append(f"({path.name})")
    out.append("G0 X%.3f Y%.3f" % pts[0])
    out.append(f"G0 Z{RAPID_Z + lift:.3f}")
    out.append(f"G1 Z{lift:.3f} F{j.plunge:.0f}")
    z = 0.0
    for lap in range(laps + 1):
        for a, b in zip(stops, stops[1:]):
            if b - a < 1e-6:
                continue
            on_tab = any(abs((a + b) / 2 - t) < half for t in path.tabs)
            za, zb = (max(j.bottom, j.bottom * (lap + s / total) / laps) for s in (a, b))
            if on_tab:
                za, zb = max(za, j.tab_top), max(zb, j.tab_top)
            if abs(za - z) > 1e-6:
                out.append(f"G1 Z{za + lift:.3f} F{j.plunge:.0f}")
            f = min(feed, j.plunge * math.hypot(b - a, za - zb) / (za - zb)) if za - zb > 1e-6 else feed
            out.append("G1 X%.3f Y%.3f Z%.3f F%.0f" % (*where[b], zb + lift, max(f, 1)))
            z = zb
    out.append(f"G0 Z{j.safe + lift:.3f}")
    return out


def drawing(part, name="PART"):
    """Draw the true shape once with a pen. Z0 is the pen on the paper; no command starts the spindle."""
    name = "".join(c for c in name.upper() if c.isalnum() or c in " -_")[:40]
    out = [f"({name} - PEN DRAWING, SPINDLE OFF)", "G21 G90 G94 G17 G54", "M5", "G0 Z5.000"]
    for ring in (*part.interiors, part.exterior):
        pts = list(ring.simplify(0.005).coords)
        out += ["G0 X%.3f Y%.3f" % pts[0][:2], "G0 Z1.000", "G1 Z0.000 F200"]
        out += ["G1 X%.3f Y%.3f F500" % p[:2] for p in pts[1:]]
        out.append("G0 Z5.000")
    return "\n".join([*out, "M5", "G0 Z15.000", "G0 X0 Y0", "M30"]) + "\n"


def gcode(paths, j, name="PART", air=False):
    lift = AIR_LIFT if air else 0.0
    name = "".join(c for c in name.upper() if c.isalnum() or c in " -_")[:40]
    out = [
        f"({name}{' - AIR CUT, SPINDLE OFF' if air else ''})",
        f"({j.material.upper()} {j.thickness:g} MM, FLAT END MILL {j.cutter:g} MM, GRBL)",
        "(Z ZERO IS THE TOP OF THE PLATE)",
        "G21 G90 G94 G17 G54",
        "M5",
        f"G0 Z{j.safe + lift:.3f}",
    ]
    if not air:
        out += [f"M3 S{j.speed}", "G4 P5"]
    for p in paths:
        out += _cut(p, j, lift)
    out += ["M5", f"G0 Z{15 + lift:.3f}", "G0 X0 Y0", "M30"]
    return "\n".join(out) + "\n"
