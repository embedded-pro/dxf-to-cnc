import pytest

from dxf_to_cnc import grbl, service, simulate


class Fake:
    """A small GRBL 1.1 stand-in on a serial-like object."""

    def __init__(self, settings=None, zero=(-150, -100, -40), fail=None, stop_at=None):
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
                self.out.append(f"<{self.state}|MPos:0,0,0>")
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
        elif x == "$$":
            self.out += [f"${k}={v}" for k, v in self.set.items()]
        elif x == "$#":
            self.out += ["[G54:%s,%s,%s]" % self.zero, "[G92:0.000,0.000,0.000]", "[TLO:0.000]"]
        else:
            (self.checked if self.state == "Check" else self.ran).append(x)
            if self.fail and self.fail in x:
                self.out.append("error:20")
                return
            if self.stop_at and len(self.ran) == self.stop_at:
                raise KeyboardInterrupt
        self.out.append("ok")


@pytest.fixture
def text(plate):
    return service.make(plate, "part", "mdf", 6, 2).cut


def test_good_program_is_checked_then_run_completely(text):
    f, lines = Fake(), grbl.program_lines(text)
    g = grbl.Grbl(f, wake=0)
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
        grbl.Grbl(Fake(**fake), wake=0).check_ready(simulate.parse(text))


def test_locked_machine_is_refused(text):
    f = Fake()
    f.state = "Alarm"
    with pytest.raises(grbl.MachineError, match="Alarm"):
        grbl.Grbl(f, wake=0).run(grbl.program_lines(text))
    assert not f.ran


def test_a_line_that_grbl_refuses_never_runs(text):
    f = Fake(fail="M3")
    with pytest.raises(grbl.MachineError, match="error:20"):
        grbl.Grbl(f, wake=0).dry_run(grbl.program_lines(text))
    assert not f.ran and f.state == "Idle"


@pytest.mark.parametrize("fake, error", [(dict(fail="M3"), grbl.MachineError), (dict(stop_at=50), KeyboardInterrupt)])
def test_an_error_or_ctrl_c_holds_and_resets(text, fake, error):
    f = Fake(**fake)
    with pytest.raises(error):
        grbl.Grbl(f, wake=0).run(grbl.program_lines(text))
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
