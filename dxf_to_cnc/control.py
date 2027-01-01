"""The machine panel's side on this computer: one connection, spindle locked off, short steps only."""
import math
import re
import threading
import time

import serial
from serial.tools import list_ports

from . import dryrun, grbl, simulate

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
        self._job = None  # the program that runs, or the last one
        self._thread = None

    def state(self):
        """What the page shows. It never waits for a running homing cycle."""
        if self._g is None:
            return {"connected": False, "ports": [{"name": p.device, "text": p.description} for p in list_ports.comports()]}
        out = {"connected": True, "port": self._port, "homed": self._homed, "state": "Home"}
        job = self._job
        if job:
            out["job"] = {k: job[k] for k in ("mode", "phase", "done", "error")}
        if job and job["phase"] in ("check", "run"):
            return self._place({**out, "state": "Check" if job["phase"] == "check" else "Run"}, self._g.last)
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
        if m := re.search(r"\|Pn:(\w+)", s):
            out["switches"] = m[1]
        return self._place(out, s)

    def _place(self, out, s):
        if m := re.search(r"MPos:([-\d.]+),([-\d.]+),([-\d.]+)", s):
            machine = [float(v) for v in m.groups()]
            out["machine"] = machine
            out["work"] = [round(a - b, 3) + 0.0 for a, b in zip(machine, self._offset)]
        return out

    def do(self, action, q):
        """Run one button. Stop does not wait for anything."""
        if action == "stop":
            return self.stop()
        if action == "connect":
            return self._connect(str(q.get("port", "")))
        if action not in ("disconnect", "home", "reset", "jog", "zero", "run"):
            raise grbl.MachineError("Unknown button.")
        if self._g is None:
            raise grbl.MachineError("Connect to the machine first.")
        if action == "run":
            return self._start(str(q.get("text", "")), str(q.get("mode")))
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
        if self._running():
            g.cancel.set()
            g.s.write(b"!")
            return
        # A jog ends with its own signal and keeps the position. Homing ends only with a reset.
        g.s.write(b"\x18" if self._homing else b"\x85")
        if self._homing:
            self._homed = False

    def _running(self):
        return self._thread is not None and self._thread.is_alive()

    def _start(self, text, mode):
        """Run a pen drawing as it is, or any program as a dry run. Nothing here can cut."""
        if mode == "draw":
            report = grbl.check_file(text)
            if report.spindle or report.bounds[4] < 0:
                raise grbl.MachineError("This program cuts. The page runs only pen drawings and dry runs.")
            lines = simulate.clean(text)
        elif mode == "dry":
            lines, report = dryrun.program(text)
        else:
            raise grbl.MachineError("Unknown button.")
        if self._running() or not self._lock.acquire(timeout=3):
            raise grbl.MachineError("The machine is busy. Wait, or press Stop.")
        try:
            self._need_home()
            self._g.lock_spindle()
            self._g.check_ready(report)
            self._job = {"mode": mode, "phase": "check", "done": 0.0, "error": ""}
            self._thread = threading.Thread(target=self._work, args=(self._g, lines, _times(report, len(lines))), daemon=True)
            self._thread.start()
        except BaseException:
            self._lock.release()
            raise

    def _work(self, g, lines, times):
        """Runs in its own thread and holds the lock until the machine is ready again."""
        job = self._job
        try:
            g.dry_run(lines)
            g.lock_spindle()
            job["phase"] = "run"
            g.run(lines, lambda i, n: job.update(done=times[i]))
            job.update(phase="done", done=1.0)
        except grbl.Cancelled:
            job.update(phase="stopped")
        except (grbl.MachineError, serial.SerialException, OSError) as e:
            job.update(phase="failed", error=str(e))
        finally:
            g.cancel.clear()
            if job["phase"] in ("stopped", "failed"):
                time.sleep(1.0)
                g.s.reset_input_buffer()
            self._lock.release()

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
            self._g, self._port, self._homed, self._job = g, port, False, None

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


def _times(report, n):
    """Part of the time that has passed after each line, 0 to 1."""
    spent = [0.0] * (n + 1)
    for m in report.moves:
        spent[m.line] += math.dist(m.a, m.b) / (simulate.RAPID_SPEED if m.rapid else m.feed)
    total, t, out = sum(spent) or 1.0, 0.0, []
    for v in spent:
        t += v
        out.append(min(1.0, t / total))
    return out
