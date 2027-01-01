"""Command line: make, simulate, web, ports, machine, dry-run, send."""
import argparse
import sys
import time
import webbrowser
from pathlib import Path

import serial
from serial.tools import list_ports

from . import cam, dryrun, grbl, service, simulate, web

MACHINE_HELP = """Commands:
  x 10 | y -10 | z 5   move that far, in mm (at most 100, Z 50)
  zero xy | zero z     set the work zero here
  ?                    show state and position
  home                 run homing. Check the directions first
  reset                end a safety stop after a limit switch. Nothing moves
  unlock               clear the alarm lock without homing. Limits are then unknown: move with care
  quit
Ctrl+C stops a move. The red button on the machine is the real emergency stop."""


def make(a):
    changes = dict(feed=a.feed, plunge=a.plunge, depth=a.depth, speed=a.speed)
    src = Path(a.dxf)
    r = service.make(str(src), src.stem, a.material, a.thickness, a.cutter, a.zero, a.layer, **changes)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for tail, text in (("-0-draw.nc", r.draw), ("-1-air.nc", r.air), ("-2-cut.nc", r.cut), (".svg", r.svg)):
        (out / (src.stem + tail)).write_text(text, encoding="utf-8")
        print("Wrote", out / (src.stem + tail))
    print(f"Part {r.size[0]:.1f} x {r.size[1]:.1f} mm, about {r.minutes:.0f} minutes. The simulation passed.")
    for n in r.notes:
        print("Note:", n)


def show(a):
    src = Path(a.file)
    r = simulate.check_motion(src.read_text(encoding="utf-8"))
    if not r.moves:
        raise ValueError(" ".join(r.errors))
    x0, x1, y0, y1, z0, z1 = r.bounds
    print(f"X {x0:.1f}..{x1:.1f}  Y {y0:.1f}..{y1:.1f}  Z {z0:.1f}..{z1:.1f} mm, about {r.minutes:.0f} minutes.")
    print("Spindle:", "the program starts it" if r.spindle else "stays off")
    page = src.with_name(src.stem + "-simulation.html")
    page.write_text(web.player_page(src.name, simulate.track(r, a.cutter)), encoding="utf-8")
    print("Wrote", page)
    if not a.no_open:
        webbrowser.open(page.resolve().as_uri())
    if not r.ok:
        raise ValueError("The program fails its check: " + " ".join(r.errors))
    print("The motion check passed. Only 'make' compares a program with the drawing.")


def dry_run(a):
    lines, report = dryrun.program(Path(a.file).read_text(encoding="utf-8"), a.height, a.box)
    x0, x1, y0, y1, z0, z1 = report.bounds
    print(f"Dry run: X {x0:.1f}..{x1:.1f}  Y {y0:.1f}..{y1:.1f}, at least {z0:.1f} mm above Z zero, "
          f"about {report.minutes:.0f} minutes. No spindle command in it.")
    g = grbl.Grbl(a.port)
    g.lock_spindle()
    print("The controller confirms: spindle off.")
    for n in g.check_ready(report):
        print("Note:", n)
    g.dry_run(lines)
    g.lock_spindle()
    print("The controller accepts every line.")
    print("Switch the spindle's own power off too, if it has a switch or a plug. Software cannot see a hand switch.")
    if input("Z zero set on the plate, path clear, hand near the red button? Type dry to start: ").strip().lower() != "dry":
        print("Nothing was started.")
        return
    _run(g, lines)


def _run(g, lines):
    shown = -1

    def progress(i, n):
        nonlocal shown
        if (done := 100 * i // n) != shown:
            shown = done
            print(f"\r{done} %  (Ctrl+C stops)", end="", flush=True)

    try:
        g.run(lines, progress)
    except KeyboardInterrupt:
        sys.exit("\nStopped. Check that the spindle stands still. Home and set the zero again before the next run.")
    print("\nFinished.")


def ports(_):
    found = list(list_ports.comports())
    for p in found:
        print(p.device, "-", p.description)
    if not found:
        print("No serial port found.")


def machine(a):
    g = grbl.Grbl(a.port)
    try:
        g.status()
    except grbl.MachineError:
        g.reset()
    info = g.send("$I") + g.send("$$") + g.send("$#")
    name = time.strftime("grbl-settings-%Y%m%d-%H%M%S.txt")
    Path(name).write_text("\n".join(info) + "\n", encoding="utf-8")
    print("\n".join(info), f"\n\nSaved in {name}\n{g.status()}\n\n{MACHINE_HELP}")
    while True:
        try:
            c = input("> ").strip().lower().replace(",", ".")
            w = c.split()
            if c == "quit":
                return
            if len(w) == 2 and w[0] in ("x", "y", "z"):
                g.jog(w[0].upper(), float(w[1]))
                print(g.status())
            elif c in ("zero xy", "zero z"):
                g.need_idle()
                g.send("G10 L20 P1 X0 Y0" if c == "zero xy" else "G10 L20 P1 Z0")
                print("Zero set.")
            elif c == "?":
                print(g.status())
            elif c == "home":
                if input("Path clear, hand near the red button? Type yes: ").strip().lower() == "yes":
                    g.send("$H", 90)
                    print(g.status())
            elif c == "reset":
                g.reset()
                print(g.status())
            elif c == "unlock":
                print("\n".join(g.send("$X")))
            elif c:
                print(MACHINE_HELP)
        except ValueError:
            print("Type a number, for example: x 10")
        except grbl.MachineError as e:
            print("Problem:", e)
        except KeyboardInterrupt:
            print("Stopped. Type quit to leave.")
        except EOFError:
            return


def send(a):
    text = Path(a.file).read_text(encoding="utf-8")
    report = grbl.check_file(text)
    lines = grbl.program_lines(text)
    x0, x1, y0, y1, z0, z1 = report.bounds
    print(f"X {x0:.1f}..{x1:.1f}  Y {y0:.1f}..{y1:.1f}  Z {z0:.1f}..{z1:.1f} mm, about {report.minutes:.0f} minutes.")
    g = grbl.Grbl(a.port, spindle=report.spindle)
    for n in g.check_ready(report):
        print("Note:", n)
    print("The controller now reads the whole program without moving...")
    g.dry_run(lines)
    print("It accepts every line.")
    word = "cut" if report.spindle or z0 < 0 else "draw" if z0 < 2 else "air"
    if word == "cut":
        print("THE SPINDLE WILL START. Plate clamped, clamps clear, glasses on? Stay at the machine until it ends.")
    elif word == "draw":
        print("Pen drawing, spindle off. Is the cutter out, and the pen tip just on the paper at Z zero?")
    else:
        print("Air cut, spindle off. Watch that the cutter stays above the plate and clear of the clamps.")
    if input(f"Hand near the red button. Type {word} to start: ").strip().lower() != word:
        print("Nothing was started.")
        return
    _run(g, lines)


def main(argv=None):
    p = argparse.ArgumentParser(prog="dxf-to-cnc", description=__doc__)
    sub = p.add_subparsers(required=True)
    m = sub.add_parser("make", help="make checked G-code from a DXF")
    m.add_argument("dxf")
    m.add_argument("--material", choices=list(cam.MATERIALS), default="mdf")
    m.add_argument("--thickness", type=float, required=True, help="measured plate thickness, mm")
    m.add_argument("--cutter", type=float, default=2.0, help="cutter diameter, mm")
    m.add_argument("--zero", choices=("centre", "corner"), default="centre")
    m.add_argument("--layer", help="layer to cut")
    for name, text in (("feed", "mm/min"), ("plunge", "mm/min"), ("depth", "mm per lap")):
        m.add_argument(f"--{name}", type=float, help=text)
    m.add_argument("--speed", type=int, help="rpm")
    m.add_argument("--out", default=".", help="folder for the files")
    m.set_defaults(run=make)
    v = sub.add_parser("simulate", help="play a program on the screen. No machine needed")
    v.add_argument("file")
    v.add_argument("--cutter", type=float, default=2.0, help="cutter diameter, mm")
    v.add_argument("--no-open", action="store_true", help="write the page, but do not open it")
    v.set_defaults(run=show)
    w = sub.add_parser("web", help="open the page on this computer")
    w.add_argument("--port", type=int, default=8020)
    w.set_defaults(run=lambda a: web.serve(a.port))
    sub.add_parser("ports", help="list the serial ports").set_defaults(run=ports)
    t = sub.add_parser("machine", help="read the settings and jog. Never starts the spindle")
    t.add_argument("port")
    t.set_defaults(run=machine)
    d = sub.add_parser("dry-run", help="move the machine above the plate, with the spindle locked off")
    d.add_argument("port")
    d.add_argument("file")
    d.add_argument("--height", type=float, default=dryrun.CLEAR, help="lowest height above Z zero, mm")
    d.add_argument("--box", action="store_true", help="only once around the work area, to check the clamps")
    d.set_defaults(run=dry_run)
    s = sub.add_parser("send", help="check a program and run it on the machine")
    s.add_argument("port")
    s.add_argument("file")
    s.set_defaults(run=send)
    a = p.parse_args(argv)
    try:
        a.run(a)
    except (ValueError, OSError, grbl.MachineError, serial.SerialException) as e:
        sys.exit(f"Problem: {e}")


if __name__ == "__main__":
    main()
