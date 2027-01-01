# dxf-to-cnc

Turns the DXF of a flat plate into checked G-code and sends it to a GRBL 1.1 CNC router.

> **Status: not tested on a real machine yet.** The programs pass a simulation and the sender passes tests against a
> stand-in controller. Start with the machine test below, then the air cut, then MDF.

```mermaid
flowchart LR
    DXF --> Paths[Cutter paths and tabs] --> G[G-code] --> Sim{Simulation}
    Sim -- fails --> Stop[No file]
    Sim -- passes --> Files[Air cut + cutting program] --> Dry[Dry run, spindle locked off] --> Run[Cut, a person at the machine]
```

## Install

Python 3.10 or later:

```bash
git clone https://github.com/embedded-pro/dxf-to-cnc
```

```bash
cd dxf-to-cnc
```

```bash
pip install -e .
```

If the command `dxf-to-cnc` is not found, use `python -m dxf_to_cnc`.

## 1. Test the machine

Spindle off, table empty. Close every other CNC program first, because only one can use the port.

```bash
dxf-to-cnc ports
```

```bash
dxf-to-cnc machine COM5
```

This saves the controller's settings to a file. Then it waits for small moves, such as `x 10`. Check that X+ moves the
cutter right, Y+ brings the table towards you and Z+ lifts the cutter. Only then type `home`.

Find out which switches your machine has. An end without a switch has no protection: measure the travel, set `$130` to
`$132` a little below it, and turn on soft limits with `$20=1`.

## 2. Make the programs

On a page on your own computer:

```bash
dxf-to-cnc web
```

Or on the command line:

```bash
dxf-to-cnc make plate.dxf --material mdf --thickness 6 --cutter 2
```

The page has two tabs: **DXF** makes the programs, **G-code** opens a program from a file or from text. Both show the
machine and the cut in 3D. The **Machine** panel connects, homes, moves X, Y and Z by a step that you choose, and sets the
work zero. From the page you can run a pen drawing, or any program as a dry run. The spindle is locked off there, so a
cutting program runs only from the command line. Each end needs a switch or a soft limit before you use it.

Both give an air cut (10 mm higher, spindle off) and a cutting program. No file is written if the simulation finds a
fault.

## 3. Simulate, no machine

The page plays the job after it makes it. To play any program file:

```bash
dxf-to-cnc simulate plate-2-cut.nc
```

## 4. Dry run, spindle locked off

1. Clamp the plate on a flat scrap board. Keep the clamps away from the cutter's path.
2. In `machine`, move to the zero point and type `zero xy`. Lower the cutter to the top of the plate and type `zero z`.
   Then raise it again and type `quit`.
3. Switch off the spindle's own power, if it has a switch or a plug.
4. Go once around the work area, 5 mm above the plate, to check the clamps:

```bash
dxf-to-cnc dry-run COM5 plate-2-cut.nc --box
```

5. Run the whole path above the plate:

```bash
dxf-to-cnc dry-run COM5 plate-2-cut.nc
```

`dry-run` keeps the spindle off in four ways. It removes every spindle command from the program. The sender refuses any
that is left. The controller must confirm that the spindle is off before the first move. If the controller reports
the spindle on during the run, the machine stops. Software cannot see a hand switch on the spindle.

## 5. Draw with a pen

`make` also writes `plate-0-draw.nc`. It draws the true shape once, so you can measure it and see if it is mirrored.

1. Unplug the spindle and take the cutter out. Fix a fine pen to the spindle, upright.
2. Tape paper on something soft, such as a few sheets of cardboard.
3. Home. Set `zero xy` in the middle of the paper, and `zero z` where the pen just draws a line.

```bash
dxf-to-cnc send COM5 plate-0-draw.nc
```

## 6. Cut

```bash
dxf-to-cnc send COM5 plate-2-cut.nc
```

**Safety**

- Stay at the machine until the spindle stands still. A jammed cutter can start a fire.
- The red button is the emergency stop. Ctrl+C needs the computer and the cable to work.
- After any stop, home and set the zero again.

## What it checks

- The part: one closed outline, holes inside it, room for the cutter.
- The program: no cut into the part, nothing left uncut, no loose piece, not too deep, no low fast move.
- The machine: ready, laser mode off, enough travel, and every line accepted by GRBL before it moves.

It does not know your clamps, the cutter you fitted, or where the plate really is.

## Limits

- One flat part per file, cut through. No pockets, countersinks or threads.
- The cutter leaves sharp inside corners round. The tool says so.
- `mdf` and `aluminium` have cautious starting values that nobody has tested. Aluminium is slow with them.
- `simulate` shows the program, not the forces, the clamps or a cutter that slips.
- The 3D machine is a rough picture. It does not check for collisions.
- G-code from other programs works if it uses G0 to G3 with I and J, in mm, absolute, without tool changes.

## Next

1. Correct the values after the first MDF and aluminium plates.
2. Run cutting programs from the web page.
3. An Ethernet board next to the machine that stores the whole job, so that a lost connection cannot stop a cut halfway.
   Reach it through a VPN only.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest
```

The 3D view uses [three.js](https://threejs.org) 0.170 (MIT), kept in `dxf_to_cnc/vendor`, so the page works offline.
