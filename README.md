# dxf-to-cnc

Turns the DXF of a flat plate into checked G-code and sends it to a GRBL 1.1 CNC router.

> **Status: not tested on a real machine yet.** The programs pass a simulation and the sender passes tests against a
> stand-in controller. Start with the machine test below, then the air cut, then MDF.

```mermaid
flowchart LR
    DXF --> Paths[Cutter paths and tabs] --> G[G-code] --> Sim{Simulation}
    Sim -- fails --> Stop[No file]
    Sim -- passes --> Files[Air cut + cutting program] --> Dry{GRBL reads it without moving} --> Run[Run, a person at the machine]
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

## 2. Make the programs

On a page on your own computer:

```bash
dxf-to-cnc web
```

Or on the command line:

```bash
dxf-to-cnc make plate.dxf --material mdf --thickness 6 --cutter 2
```

Both give an air cut (10 mm higher, spindle off) and a cutting program. No file is written if the simulation finds a
fault.

## 3. Run

1. Clamp the plate on a flat scrap board. Keep the clamps away from the cutter's path.
2. In `machine`, move to the zero point and type `zero xy`. Lower the cutter to the top of the plate and type `zero z`.
   Then raise it again and type `quit`.
3. Run the air cut:

```bash
dxf-to-cnc send COM5 plate-1-air.nc
```

4. Run the cutting program:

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
- The web page makes files. It does not control the machine.

## Next

1. Correct the values after the first MDF and aluminium plates.
2. Run and stop from the web page.
3. An Ethernet board next to the machine that stores the whole job, so that a lost connection cannot stop a cut halfway.
   Reach it through a VPN only.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest
```
