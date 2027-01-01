import pytest

from dxf_to_cnc import dryrun, grbl, service, simulate


class Fake:
    """A small GRBL 1.1 stand-in on a serial-like object."""

    def __init__(self, settings=None, zero=(-150, -100, -40), fail=None, stop_at=None, on_at=None):
        self.speed, self.on_at = 0, on_at
        self.set = {22: 1, 32: 0, 130: 300, 131: 205, 132: 78, **(settings or {})}
        self.zero, self.fail, self.stop_at = zero, fail, stop_at
        self.state, self.out, self.buf, self.ran, self.checked, self.real = "Idle", [], b"", [], [], []

    def reset_input_buffer(self):
        self.out.clear()

    def readline(self):
        return (self.out.pop(0) + "\r\n").encode() if self.out else b""

    def write(self, data):
        for c in data:
            c = bytes([c])
            if c == b"?":
                self.out.append(f"<{self.state}|MPos:0,0,0|FS:0,{self.speed}>")
            elif c in (b"!", b"\x18", b"\x85"):
                self.real.append(c)
                self.state = "Hold:0" if c == b"!" else "Idle"
            elif c == b"\n":
                self.line(self.buf.decode())
                self.buf = b""
            else:
                self.buf += c

    def line(self, x):
        if x == "$C":
            if self.state == "Check":
                self.state = "Idle"
                self.out.append("Grbl 1.1h ['$' for help]")
                return
            self.state = "Check"
        elif x == "$G":
            self.out.append(f"[GC:G0 G54 G17 G21 G90 G94 {'M3' if self.speed else 'M5'} M9 T0 F0 S0]")
        elif x == "$$":
            self.out += [f"${k}={v}" for k, v in self.set.items()]
        elif x == "$#":
            self.out += ["[G54:%s,%s,%s]" % self.zero, "[G92:0.000,0.000,0.000]", "[TLO:0.000]"]
        else:
            (self.checked if self.state == "Check" else self.ran).append(x)
            if self.state != "Check" and ("M3" in x.split() or len(self.ran) == self.on_at):
                self.speed = 10000
            if self.fail and self.fail in x:
                self.out.append(getattr(self, "error", "error:20"))
                return
            if self.stop_at and len(self.ran) == self.stop_at:
                raise KeyboardInterrupt
        if x == "$H" and hasattr(self, "slow"):
            return
        if self.state != "Check" and len(self.ran) == getattr(self, "mute_at", -1):
            return
        self.out.append("ok")


@pytest.fixture
def text(plate):
    return service.make(plate, "part", "mdf", 6, 2).cut


def test_good_program_is_checked_then_run_completely(text):
    f, lines = Fake(), grbl.program_lines(text)
    g = grbl.Grbl(f, wake=0, spindle=True)
    assert g.check_ready(simulate.parse(text)) == []
    g.dry_run(lines)
    assert f.checked == lines and not f.ran
    g.run(lines)
    assert f.ran == lines and not f.real


@pytest.mark.parametrize("fake, message", [
    (dict(settings={32: 1}), "Laser mode"),
    (dict(settings={131: 40}), "needs 46 mm on Y"),
    (dict(zero=(-10, -100, -40)), "leaves the travel on X"),
    (dict(zero=(-150, -100, -5)), "leaves the travel on Z"),
])
def test_machine_that_cannot_run_it_is_refused(text, fake, message):
    with pytest.raises(grbl.MachineError, match=message):
        grbl.Grbl(Fake(**fake), wake=0, spindle=True).check_ready(simulate.parse(text))


def test_locked_machine_is_refused(text):
    f = Fake()
    f.state = "Alarm"
    with pytest.raises(grbl.MachineError, match="Alarm"):
        grbl.Grbl(f, wake=0, spindle=True).run(grbl.program_lines(text))
    assert not f.ran


def test_a_line_that_grbl_refuses_never_runs(text):
    f = Fake(fail="M3")
    with pytest.raises(grbl.MachineError, match="error:20"):
        grbl.Grbl(f, wake=0, spindle=True).dry_run(grbl.program_lines(text))
    assert not f.ran and f.state == "Idle"


@pytest.mark.parametrize("fake, error", [(dict(fail="M3"), grbl.MachineError), (dict(stop_at=50), KeyboardInterrupt)])
def test_an_error_or_ctrl_c_holds_and_resets(text, fake, error):
    f = Fake(**fake)
    with pytest.raises(error):
        grbl.Grbl(f, wake=0, spindle=True).run(grbl.program_lines(text))
    assert f.real == [b"!", b"\x18"]


@pytest.mark.parametrize("axis, mm", [("X", 101), ("Z", -51), ("Y", 0), ("X", float("nan"))])
def test_jog_limits(axis, mm):
    f = Fake()
    with pytest.raises(grbl.MachineError):
        grbl.Grbl(f, wake=0).jog(axis, mm)
    assert not f.ran


def test_unsafe_file_is_refused():
    with pytest.raises(grbl.MachineError):
        grbl.check_file("G21 G90 G94 G17 G54\nG0 Z5\nG0 Z-5\nM30\n")


def test_opening_the_port_does_not_restart_the_controller(monkeypatch):
    seen = []

    class Port:
        def __init__(self, port, *a, **k):
            assert port is None

        def open(self):
            seen.append((self.port, self.dtr, self.rts))

    monkeypatch.setattr(grbl.serial, "Serial", Port)
    grbl.open_port("COM6")
    assert seen == [("COM6", False, False)]


# Dry run: the spindle must stay off.

@pytest.mark.parametrize("box", [False, True])
def test_dry_run_stays_above_and_never_starts_the_spindle(text, box):
    f = Fake()
    lines, report = dryrun.program(text, box=box)
    g = grbl.Grbl(f, wake=0)
    g.lock_spindle()
    g.check_ready(report)
    g.dry_run(lines)
    g.run(lines)
    assert report.bounds[4] >= 5 and report.bounds[:4] == simulate.parse(text).bounds[:4]
    assert not any("M3" in x.split() or "M4" in x or "S" in x for x in f.ran + f.checked)
    assert f.speed == 0 and not f.real


@pytest.mark.parametrize("line", ["M3", "M03 S10000", "m3 s500", "G1 X1 M4", "S8000", "M3S1"])
def test_locked_sender_blocks_every_spindle_command(line):
    f = Fake()
    with pytest.raises(grbl.MachineError, match="Blocked"):
        grbl.Grbl(f, wake=0).send(line)
    assert not f.ran and not f.buf


def test_cutting_program_on_a_locked_sender_never_reaches_the_spindle(text):
    f = Fake()
    with pytest.raises(grbl.MachineError, match="Blocked"):
        grbl.Grbl(f, wake=0).run(grbl.program_lines(text))
    assert f.speed == 0 and f.real == [b"!", b"\x18"]


def test_dry_run_stops_when_the_spindle_turns_anyway(text):
    f = Fake(on_at=1)
    with pytest.raises(grbl.MachineError, match="spindle is on"):
        grbl.Grbl(f, wake=0).run(dryrun.program(text)[0])
    assert f.real == [b"!", b"\x18"]


def test_lock_refuses_a_spindle_that_does_not_stop():
    f = Fake()
    f.speed = 10000
    with pytest.raises(grbl.MachineError, match="does not confirm"):
        grbl.Grbl(f, wake=0).lock_spindle()


@pytest.mark.parametrize("height", [1, 60, float("nan")])
def test_dry_run_height_limits(text, height):
    with pytest.raises(ValueError):
        dryrun.program(text, height)
