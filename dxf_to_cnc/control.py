"""The machine panel's side on this computer: one connection, spindle locked off, short steps only."""
import math
import re
import threading

import serial
from serial.tools import list_ports

from . import grbl

STEP_MAX = {"X": 50.0, "Y": 50.0, "Z": 10.0}


class Control:
    def __init__(self, open_grbl=grbl.Grbl):
        self._open = open_grbl
        self._lock = threading.Lock()
        self._g = None
        self._port = ""
        self._offset = [0.0, 0.0, 0.0]
        self._homed = False
        self._homing = False

    def state(self):
        """What the page shows. It never waits for a running homing cycle."""
        if self._g is None:
            return {"connected": False, "ports": [{"name": p.device, "text": p.description} for p in list_ports.comports()]}
        out = {"connected": True, "port": self._port, "homed": self._homed, "state": "Home"}
        if self._homing or not self._lock.acquire(timeout=3):
            return out
        try:
            s = self._g.status()
        except (grbl.MachineError, serial.SerialException) as e:
            return {**out, "state": "Silent", "homed": False, "error": str(e)}
        finally:
            self._lock.release()
        out["state"] = re.match(r"<(\w+)", s)[1]
        if out["state"] == "Alarm":
            self._homed = out["homed"] = False
        if m := re.search(r"MPos:([-\d.]+),([-\d.]+),([-\d.]+)", s):
            machine = [float(v) for v in m.groups()]
            out["machine"] = machine
            out["work"] = [round(a - b, 3) + 0.0 for a, b in zip(machine, self._offset)]
        if m := re.search(r"\|Pn:(\w+)", s):
            out["switches"] = m[1]
        return out

    def do(self, action, q):
        """Run one button. Stop does not wait for anything."""
        if action == "stop":
            return self.stop()
        if action == "connect":
            return self._connect(str(q.get("port", "")))
        if action not in ("disconnect", "home", "reset", "jog", "zero"):
            raise grbl.MachineError("Unknown button.")
        if self._g is None:
            raise grbl.MachineError("Connect to the machine first.")
        if self._homing or not self._lock.acquire(timeout=3):
            raise grbl.MachineError("The machine is busy. Wait, or press Stop.")
        try:
            getattr(self, "_" + action)(q)
        except serial.SerialException as e:
            self._drop()
            raise grbl.MachineError(f"The connection was lost: {e}") from e
        finally:
            self._lock.release()

    def stop(self):
        g = self._g
        if g is None:
            return
        # A jog ends with its own signal and keeps the position. Homing ends only with a reset.
        g.s.write(b"\x18" if self._homing else b"\x85")
        if self._homing:
            self._homed = False

    def _connect(self, port):
        with self._lock:
            if self._g is not None:
                raise grbl.MachineError("Already connected.")
            if port not in [p.device for p in list_ports.comports()]:
                raise grbl.MachineError("Choose a port from the list.")
            try:
                g = self._open(port)
            except serial.SerialException as e:
                raise grbl.MachineError(f"Cannot open {port}. Close every other CNC program. ({e})") from e
            try:
                try:
                    g.status()
                except grbl.MachineError:
                    g.reset()
                self._offset = g.work_zero()
            except BaseException:
                g.s.close()
                raise
            self._g, self._port, self._homed = g, port, False

    def _drop(self):
        g, self._g, self._homed = self._g, None, False
        try:
            g.s.close()
        except (OSError, serial.SerialException):
            pass

    def _disconnect(self, q):
        if self._g.state() not in ("Idle", "Alarm"):
            raise grbl.MachineError("The machine still moves. Press Stop first.")
        self._drop()

    def _home(self, q):
        self._homed = False
        if "|Pn:" in self._g.status():
            raise grbl.MachineError("A limit switch is pressed. Turn that axis away from it by hand, then home.")
        self._homing = True
        try:
            self._g.send("$H", 90)
            self._homed = True
        except BaseException:
            self._g.s.write(b"\x18")
            raise
        finally:
            self._homing = False

    def _reset(self, q):
        self._homed = False
        self._g.reset()

    def _need_home(self):
        if not self._homed:
            raise grbl.MachineError("Home first. Without it the machine does not know where its ends are.")
        self._g.need_idle()

    def _jog(self, q):
        axis, mm = str(q.get("axis")), float(q.get("mm", 0))
        if axis not in STEP_MAX or not (math.isfinite(mm) and 0 < abs(mm) <= STEP_MAX[axis]):
            raise grbl.MachineError("This step is not allowed.")
        self._need_home()
        self._g.start_jog(axis, mm)

    def _zero(self, q):
        axes = str(q.get("axes"))
        if axes not in ("XY", "Z"):
            raise grbl.MachineError("Unknown axes.")
        self._need_home()
        self._g.send("G10 L20 P1 " + " ".join(f"{a}0" for a in axes))
        self._offset = self._g.work_zero()
