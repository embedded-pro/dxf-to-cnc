"""Reads one flat part from a DXF: an outline and its holes, in mm."""
import io
import math

import ezdxf
from ezdxf import path, units
from shapely import affinity
from shapely.geometry import Polygon

FLATTEN = 0.005
JOIN = 0.01
SHAPES = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE"}


class DrawingError(ValueError):
    pass


def layers(doc):
    return sorted({e.dxf.layer for e in doc.modelspace() if e.dxftype() in SHAPES})


def read(source):
    """Open a DXF from a file name or from its bytes."""
    try:
        if isinstance(source, bytes):
            return ezdxf.read(io.StringIO(source.decode("utf-8", "surrogateescape").replace("\r\n", "\n")))
        return ezdxf.readfile(source)
    except (OSError, ezdxf.DXFError) as e:
        raise DrawingError(f"This is not a readable DXF file: {e}") from e


def _pick_layers(doc, layer):
    names = layers(doc)
    if layer:
        if layer not in names:
            raise DrawingError(f"No shapes on layer '{layer}'. Layers with shapes: {', '.join(names)}")
        return {layer}
    if "CUT" in names:
        return {"CUT"}
    return {n for n in names if "NOT_CUT" not in n.upper()}


def _loops(doc, chosen):
    closed, open_paths = [], []
    for e in doc.modelspace():
        if e.dxf.layer not in chosen or e.dxftype() not in SHAPES:
            continue
        points = [(v.x, v.y) for v in path.make_path(e).flattening(FLATTEN)]
        if len(points) < 2:
            continue
        (closed if len(points) > 3 and _near(points[0], points[-1]) else open_paths).append(points)
    while open_paths:
        chain = open_paths.pop()
        while not _near(chain[0], chain[-1]):
            for i, p in enumerate(open_paths):
                if _near(chain[-1], p[0]):
                    chain += p[1:]
                elif _near(chain[-1], p[-1]):
                    chain += p[-2::-1]
                else:
                    continue
                del open_paths[i]
                break
            else:
                x, y = chain[-1]
                raise DrawingError(f"A line is not closed near X {x:.2f} Y {y:.2f}. Every shape must be a closed loop.")
        closed.append(chain)
    return closed


def _without_repeats(points):
    out = points[:1]
    for p in points[1:]:
        if math.dist(p, out[-1]) > 1e-4:
            out.append(p)
    if math.dist(out[0], out[-1]) <= 1e-4:
        out.pop()
    if len(out) < 3:
        raise DrawingError("A shape has no area.")
    return out


def _near(a, b):
    return abs(a[0] - b[0]) < JOIN and abs(a[1] - b[1]) < JOIN


def load(source, layer=None, zero="centre"):
    """Return (part, notes). The part is a polygon with its zero at the centre or the lower left corner."""
    doc = read(source)
    chosen = _pick_layers(doc, layer)
    notes = []
    ignored = [n for n in layers(doc) if n not in chosen]
    if ignored:
        notes.append(f"Not cut: layer {', '.join(ignored)}.")
    polygons = []
    for loop in _loops(doc, chosen):
        p = Polygon(_without_repeats(loop))
        if not p.is_valid or p.area < 0.01:
            raise DrawingError("A shape crosses itself or has no area.")
        polygons.append(p)
    if not polygons:
        raise DrawingError("There are no closed shapes to cut.")
    polygons.sort(key=lambda p: -p.area)
    outline, holes = polygons[0], polygons[1:]
    for i, h in enumerate(holes):
        if not outline.contains(h):
            raise DrawingError("The file has more than one part, or a hole crosses the outline. Use one part per file.")
        if any(h.intersects(o) for o in holes[i + 1:]):
            raise DrawingError("Two holes touch, or one lies inside another.")
    part = Polygon(outline.exterior, [h.exterior for h in holes])

    unit = doc.header.get("$INSUNITS", 0)
    if unit == 0:
        notes.append("The file does not say its unit. Taken as mm: check the size.")
    elif unit != units.MM:
        k = units.conversion_factor(unit, units.MM)
        part = affinity.scale(part, k, k, origin=(0, 0))
        notes.append("Converted to mm: check the size.")
    x0, y0, x1, y1 = part.bounds
    dx, dy = ((x0 + x1) / 2, (y0 + y1) / 2) if zero == "centre" else (x0, y0)
    return affinity.translate(part, -dx, -dy), notes
