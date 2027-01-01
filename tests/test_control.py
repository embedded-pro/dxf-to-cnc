import threading
import time
from types import SimpleNamespace

import pytest
from test_grbl import Fake

from dxf_to_cnc import control, grbl, service


@pytest.fixture
def made(monkeypatch):
    monkeypatch.setattr(control.list_ports, "comports", lambda: [SimpleNamespace(device="COM6", description="CH340")])
    f = Fake()
    f.close = lambda: None
    c = control.Control(lambda port: grbl.Grbl(f, wake=0))
    c.do("connect", {"port": "COM6"})
    return c, f


def test_moves_need_homing_first(made):
    c, f = made
    for q in (dict(axis="X", mm=1), ):
        with pytest.raises(grbl.MachineError, match="Home first"):
            c.do("jog", q)
    with pytest.raises(grbl.MachineError, match="Home first"):
        c.do("zero", {"axes": "Z"})
    assert not f.ran


def test_home_move_and_set_zero(made):
    c, f = made
    c.do("home", {})
    c.do("jog", {"axis": "Y", "mm": -10})
    c.do("zero", {"axes": "XY"})
    c.do("zero", {"axes": "Z"})
    assert f.ran == ["$H", "$J=G91 G21 Y-10.000 F500", "G10 L20 P1 X0 Y0", "G10 L20 P1 Z0"]
    s = c.state()
    assert s["homed"] and s["work"] == [150, 100, 40]


@pytest.mark.parametrize("axis, mm", [("Z", -11), ("X", 51), ("Y", 0), ("X", float("nan")), ("A", 1), ("X S100", 1)])
def test_steps_that_are_too_long_or_strange_are_refused(made, axis, mm):
    c, f = made
    c.do("home", {})
    with pytest.raises(grbl.MachineError, match="not allowed"):
        c.do("jog", {"axis": axis, "mm": mm})
    assert f.ran == ["$H"]


def test_a_move_past_the_limit_is_explained(made):
    c, f = made
    c.do("home", {})
    f.fail = "$J"
    f.error = "error:15"
    with pytest.raises(grbl.MachineError, match="Nothing moved"):
        c.do("jog", {"axis": "X", "mm": 50})


def test_lock_after_homing_needs_homing_again(made):
    c, f = made
    c.do("home", {})
    f.state = "Alarm"
    assert not c.state()["homed"]
    f.state = "Idle"
    with pytest.raises(grbl.MachineError, match="Home first"):
        c.do("jog", {"axis": "X", "mm": 1})


def test_stop_cancels_a_jog_and_keeps_the_position(made):
    c, f = made
    c.do("home", {})
    c.do("stop", {})
    assert f.real == [b"\x85"] and c.state()["homed"]


def test_stop_works_while_homing(made):
    c, f = made
    f.slow = threading.Event()
    problem = []

    def home():
        try:
            c.do("home", {})
        except grbl.MachineError as e:
            problem.append(e)

    t = threading.Thread(target=home)
    t.start()
    while "$H" not in f.ran:
        time.sleep(0.01)
    assert c.state()["state"] == "Home"
    c.do("stop", {})
    f.out.append("Grbl 1.1f ['$' for help]")
    t.join(5)
    assert b"\x18" in f.real and problem and not c.state()["homed"]


def test_no_button_reaches_the_spindle(made):
    c, _ = made
    with pytest.raises(grbl.MachineError, match="Blocked"):
        c._g.send("M3 S1000")
    with pytest.raises(grbl.MachineError, match="Unknown button"):
        c.do("send", {})


def wait(c, *phases):
    end = time.time() + 20
    while time.time() < end:
        s = c.state()
        if s.get("job", {}).get("phase") in phases:
            return s
        time.sleep(0.02)
    raise AssertionError(c.state())


@pytest.fixture
def programs(plate):
    return service.make(plate, "part", "mdf", 6, 2)


@pytest.mark.parametrize("mode, program", [("draw", "draw"), ("dry", "cut"), ("dry", "draw")])
def test_run_from_the_page_without_the_spindle(made, programs, mode, program):
    c, f = made
    c.do("home", {})
    c.do("run", {"mode": mode, "text": getattr(programs, program)})
    assert wait(c, "done", "failed")["job"] == {"mode": mode, "phase": "done", "done": 1.0, "error": ""}
    assert f.speed == 0 and f.ran[-1] == "M30" and not any("M3" in x.split() for x in f.ran)
    c.do("jog", {"axis": "Z", "mm": 1})


def test_a_cutting_program_never_runs_as_a_drawing(made, programs):
    c, f = made
    c.do("home", {})
    with pytest.raises(grbl.MachineError, match="cuts"):
        c.do("run", {"mode": "draw", "text": programs.cut})
    assert f.ran == ["$H"]


def test_run_needs_homing(made, programs):
    c, f = made
    with pytest.raises(grbl.MachineError, match="Home first"):
        c.do("run", {"mode": "draw", "text": programs.draw})
    c.do("home", {})
    assert f.ran == ["$H"]


def test_stop_ends_a_running_program(made, programs):
    c, f = made
    c.do("home", {})
    f.mute_at = 40
    c.do("run", {"mode": "draw", "text": programs.draw})
    wait(c, "run")
    while len(f.ran) < 40:
        time.sleep(0.01)
    with pytest.raises(grbl.MachineError, match="busy"):
        c.do("jog", {"axis": "X", "mm": 1})
    c.do("stop", {})
    assert wait(c, "stopped", "failed")["job"]["phase"] == "stopped"
    assert f.real[-1] == b"\x18" and f.real[0] == b"!" and len(f.ran) == 40
