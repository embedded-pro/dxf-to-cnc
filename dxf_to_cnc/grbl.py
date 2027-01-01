"""Talks to a GRBL 1.1 controller over a serial port."""
import re
import threading
import time

import serial

from . import simulate

MAX_JOG = {"X": 100.0, "Y": 100.0, "Z": 50.0}
JOG_FEED = {"X": 500, "Y": 500, "Z": 200}


class MachineError(RuntimeError):
    pass


class Cancelled(MachineError):
    pass


def open_port(name):
    """Open without the DTR signal: DTR restarts the controller, and it then forgets its position."""
    s = serial.Serial(None, 115200, timeout=0.2, write_timeout=2)
    s.port, s.dtr, s.rts = name, False, False
    s.open()
    return s


class Grbl:
    def __init__(self, port, wake=2.0, spindle=False):
        """`port` is a port name, or an open serial-like object. Without `spindle`, no command can start the spindle."""
        self.spindle = spindle
        self.cancel = threading.Event()  # set by another thread: the running program stops
        self.last = ""
        self.s = open_port(port) if isinstance(port, str) else port
        time.sleep(wake)  # some controllers restart anyway
        self.s.reset_input_buffer()

    def _line(self):
        return self.s.readline().decode("ascii", "replace").strip()

    def send(self, text, timeout=5.0):
        """Send one line and wait for its answer. Return the other lines."""
        if not self.spindle and re.search(r"M0*[34](?!\d)|S", text.upper()):
            raise MachineError(f"Blocked: '{text}' could start the spindle.")
        self.s.write((text + "\n").encode("ascii"))
        out, end = [], time.monotonic() + timeout
        while time.monotonic() < end:
            if self.cancel.is_set():
                raise Cancelled("Stopped.")
            r = self._line()
            if r == "ok":
                return out
            if r.startswith(("error", "ALARM")):
                raise MachineError(f"The machine answered '{r}' to '{text}'.")
            if r.startswith("Grbl"):
                raise MachineError("The controller restarted.")
            if r and not r.startswith("<"):
                out.append(r)
        raise MachineError(f"The machine did not answer '{text}'.")

    def status(self):
        self.s.write(b"?")
        end = time.monotonic() + 2
        while time.monotonic() < end:
            r = self._line()
            if r.startswith("ALARM"):
                raise MachineError(f"The machine stopped with '{r}'.")
            if r.startswith("<"):
                self.last = r
                return r
        raise MachineError("The machine does not answer. Is it on? A limit switch can also have stopped it: "
                           "type 'reset' in the machine command, then home again.")

    def lock_spindle(self):
        """Switch the spindle off and let the controller confirm it."""
        self.spindle = False
        self.need_idle()
        self.send("M5")
        modes = " ".join(self.send("$G")).split()
        if "M5" not in modes:
            raise MachineError("The controller does not confirm that the spindle is off.")
        self.check_spindle_off()

    def check_spindle_off(self):
        s = self.status()
        speed = re.search(r"\|FS:[\d.]+,([\d.]+)", s)
        if (speed and float(speed[1]) > 0) or re.search(r"\|A:[FM]*[SC]", s):
            raise MachineError("The controller reports that the spindle is on. The machine is stopped.")

    def state(self):
        m = re.match(r"<(\w+)", self.status())
        return m[1] if m else "Unknown"

    def settings(self):
        return {int(k): float(v) for k, v in re.findall(r"^\$(\d+)=([\d.]+)", "\n".join(self.send("$$")), re.M)}

    def need_idle(self):
        s = self.state()
        if s != "Idle":
            raise MachineError(f"The machine is not ready: its state is {s}. Home or unlock it first.")

    def reset(self):
        """End a safety stop. Nothing moves."""
        self.s.write(b"\x18")
        time.sleep(1.5)
        self.s.reset_input_buffer()

    def start_jog(self, axis, mm):
        """Start one short move and return at once."""
        if not 0 < abs(mm) <= MAX_JOG[axis]:
            raise MachineError(f"Move {axis} by at most {MAX_JOG[axis]:.0f} mm.")
        self.need_idle()
        try:
            self.send(f"$J=G91 G21 {axis}{mm:.3f} F{JOG_FEED[axis]}")
        except MachineError as e:
            if "error:15" in str(e):
                raise MachineError("This move goes past the machine's limit. Nothing moved.") from e
            raise

    def jog(self, axis, mm):
        try:
            self.start_jog(axis, mm)
            while self.state() == "Jog":
                time.sleep(0.1)
        except BaseException:
            self.s.write(b"\x85")
            raise

    def stop(self):
        """Hold, then reset. The reset also stops the spindle."""
        self.cancel.clear()
        try:
            self.s.write(b"!")
            end = time.monotonic() + 3
            while time.monotonic() < end and not self.status().startswith(("<Hold:0", "<Idle", "<Alarm")):
                time.sleep(0.1)
        except Exception:
            pass
        finally:
            self.s.write(b"\x18")

    def work_zero(self):
        """Work zero in machine coordinates: G54 + G92, and the tool offset on Z."""
        text = "\n".join(self.send("$#"))
        out = [0.0, 0.0, 0.0]
        for name in ("G54", "G92"):
            m = re.search(rf"\[{name}:([-\d.]+),([-\d.]+),([-\d.]+)\]", text)
            if not m:
                raise MachineError("The machine did not report its zero point.")
            out = [a + float(b) for a, b in zip(out, m.groups())]
        m = re.search(r"\[TLO:([-\d.]+)", text)
        out[2] += float(m[1]) if m else 0.0
        return out

    def check_ready(self, report):
        """Refuse a program that this machine cannot run. Return warnings."""
        self.need_idle()
        s = self.settings()
        if s.get(32):
            raise MachineError("Laser mode is on ($32=1). Set $32=0 for a spindle.")
        zero, notes = self.work_zero(), []
        for i, axis in enumerate("XYZ"):
            low, high = report.bounds[2 * i], report.bounds[2 * i + 1]
            travel = s.get(130 + i)
            if travel is None:
                raise MachineError("The machine did not report its travel.")
            if high - low > travel:
                raise MachineError(f"The program needs {high - low:.0f} mm on {axis}. The machine has {travel:.0f} mm.")
            if s.get(22) and not (-travel <= low + zero[i] and high + zero[i] <= 0):
                raise MachineError(
                    f"The program leaves the travel on {axis}. Home the machine, set the zero again, or move the plate.")
        if not s.get(22):
            notes.append("Homing is off, so the position inside the travel is not checked.")
        return notes

    def dry_run(self, lines):
        """Let GRBL read every line in its check mode: nothing moves."""
        self.send("$C")
        try:
            for x in lines:
                self.send(x)
        finally:
            # Leaving check mode restarts GRBL. The position stays.
            self.s.write(b"$C\n" if self.state() == "Check" else b"\x18")
            end = time.monotonic() + 3
            while time.monotonic() < end and not self._line().startswith("Grbl"):
                pass
            time.sleep(0.2)
            self.s.reset_input_buffer()
        self.need_idle()

    def run(self, lines, progress=lambda done, total: None):
        """Send the program line by line. Any problem or Ctrl+C stops the machine."""
        self.need_idle()
        try:
            seen = 0.0
            for i, x in enumerate(lines, 1):
                self.send(x, timeout=120)
                if not self.spindle and time.monotonic() - seen > 0.5:
                    self.check_spindle_off()
                    seen = time.monotonic()
                progress(i, len(lines))
            while self.state() != "Idle":
                if self.cancel.is_set():
                    raise Cancelled("Stopped.")
                if not self.spindle:
                    self.check_spindle_off()
                time.sleep(0.2)
        except BaseException:
            self.stop()
            raise


program_lines = simulate.clean


def check_file(text):
    r = simulate.check_motion(text)
    if not r.ok:
        raise MachineError("The file fails its check: " + " ".join(r.errors))
    return r
