"""Turns any program into one that stays above the plate and has no spindle command."""
import re

from . import simulate

CLEAR = 5.0


def program(text, clear=CLEAR, box=False):
    """Return (lines, report). Raise ValueError if the result is not a safe air run."""
    if not 2 <= clear <= 50:
        raise ValueError("The height must be 2 to 50 mm.")
    source = simulate.check_motion(text)
    if not source.ok:
        raise ValueError("The file fails its check: " + " ".join(source.errors))
    lift = max(0.0, clear - source.bounds[4])
    lines = _box(source, clear) if box else _lifted(text, lift)
    result = "\n".join(lines) + "\n"
    report = simulate.check_air(result)
    if not report.ok or report.bounds[4] < clear - 0.001 or re.search(r"M0*[34](?!\d)|S", result):
        raise ValueError("The dry run is not safe: " + " ".join(report.errors))
    return lines, report


def _lifted(text, lift):
    out = ["M5"]
    for raw in text.splitlines():
        x = re.sub(r"\([^()]*\)", "", raw).strip()
        x = re.sub(r"M0*3(?!\d)|S[+-]?[\d.]+", "", x).strip()
        x = re.sub(r"Z([+-]?[\d.]+)", lambda m: f"Z{float(m[1]) + lift:.3f}", x)
        if x and not x.startswith("G4"):
            out.append(x)
    return out


def _box(source, clear):
    """Once around everything that the program touches: the quick check for clamps."""
    x0, x1, y0, y1 = source.bounds[:4]
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
    return ["M5", "G21 G90 G94 G17 G54", f"G0 Z{clear + 10:.3f}", "G0 X%.3f Y%.3f" % corners[0], f"G1 Z{clear:.3f} F200",
            *("G1 X%.3f Y%.3f F500" % c for c in corners[1:]), "M5", f"G0 Z{clear + 10:.3f}", "G0 X0 Y0", "M30"]
