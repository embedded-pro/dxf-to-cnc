"""One DXF in, checked programs and a preview out. The command line and the web page both use it."""
from dataclasses import dataclass, field

from . import cam, drawing, simulate


@dataclass
class Result:
    size: tuple
    minutes: float
    air: str
    cut: str
    draw: str
    svg: str
    track: dict
    draw_track: dict
    notes: list = field(default_factory=list)


def make(source, name, material, thickness, cutter, zero="centre", layer=None, **changes):
    """Raise ValueError when the part cannot be cut or a program fails its check."""
    if zero not in ("centre", "corner"):
        raise ValueError("The zero point must be 'centre' or 'corner'.")
    j = cam.job(material, thickness, cutter, **changes)
    part, notes = drawing.load(source, layer, zero)
    paths, more = cam.plan(part, j)
    cut, air = cam.gcode(paths, j, name), cam.gcode(paths, j, name, air=True)
    r, a = simulate.check(cut, part, thickness, cutter, j.through), simulate.check_air(air)
    draw = cam.drawing(part, name)
    d = simulate.check_drawing(draw, part)
    if not (r.ok and a.ok and d.ok):
        raise ValueError("The simulation refused the program: " + " ".join(r.errors + a.errors + d.errors))
    x0, y0, x1, y1 = part.bounds
    notes += more
    if material != "mdf":
        notes.append("The values for this material are cautious and not tested. Cut the part in MDF first.")
    return Result((x1 - x0, y1 - y0), r.minutes, air, cut, draw, preview(part, r, cutter, j.tab_top),
                  simulate.track(r, cutter), simulate.track(d, 0.5), notes)


def open_program(text, cutter):
    """Read G-code from any source. Return what the page shows; a faulty program still gives its errors."""
    r = simulate.check_motion(text)
    if not r.moves:
        raise ValueError(" ".join(r.errors) or "There are no moves in this program.")
    low = r.bounds[4]
    kind = "cut" if r.spindle or low < 0 else "draw" if low < 2 else "air"
    return dict(kind=kind, errors=r.errors, minutes=r.minutes, bounds=r.bounds,
                track=simulate.track(r, 0.5 if kind == "draw" else cutter))


def preview(part, report, cutter, tab_top):
    """Seen from above: part, cutter path and tabs."""
    x0, y0, x1, y1 = part.bounds
    e = cutter * 2 + 3
    w, h = x1 - x0 + 2 * e, y1 - y0 + 2 * e

    def d(pts):
        return "M" + "L".join(f"{x:.2f} {-y:.2f}" for x, y in pts)

    shape = "".join(d(r.coords) + "Z" for r in (part.exterior, *part.interiors))
    path, tabs = {}, {}
    for m in report.moves:
        if m.rapid or m.a[:2] == m.b[:2] or min(m.a[2], m.b[2]) >= 0:
            continue
        key = tuple(round(v, 2) for v in (*m.a[:2], *m.b[:2]))
        path[key] = max(path.get(key, 0), -m.b[2])
    deepest = max(path.values(), default=0)
    for k, z in path.items():
        if z <= -tab_top + 0.001 < deepest:
            tabs[k] = z
    lines = "".join(d((k[:2], k[2:])) for k in path)
    held = "".join(d((k[:2], k[2:])) for k in tabs)
    t = max(w, h) / 200
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0 - e:.2f} {-y1 - e:.2f} {w:.2f} {h:.2f}" role="img" '
        f'aria-label="Part from above with cutter path">'
        f'<path d="{shape}" fill="#c9d1da" fill-rule="evenodd"/>'
        f'<path d="{lines}" fill="none" stroke="#1857c4" stroke-width="{t:.2f}" stroke-linecap="round"/>'
        f'<path d="{held}" fill="none" stroke="#d96a00" stroke-width="{3 * t:.2f}" stroke-linecap="round"/>'
        f'<path d="M{-5 * t:.2f} 0H{5 * t:.2f}M0 {-5 * t:.2f}V{5 * t:.2f}" stroke="#c01530" stroke-width="{t:.2f}"/>'
        "</svg>"
    )
