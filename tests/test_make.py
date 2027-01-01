import re

import pytest
from conftest import dxf, square

from dxf_to_cnc import cam, drawing, service, simulate


def cut(source, **k):
    return service.make(source, "part", **{"material": "mdf", "thickness": 6, "cutter": 2, **k})


@pytest.fixture
def checked(plate):
    part, _ = drawing.load(plate)
    return cut(plate).cut, part


def errors(text, part, thickness=6, cutter=2):
    return " ".join(simulate.check(text, part, thickness, cutter).errors)


def test_plate_passes_in_both_materials(plate):
    assert cut(plate).size == pytest.approx((44, 44))
    assert "MDF first" in " ".join(cut(plate, material="aluminium", thickness=5).notes)


def test_air_cut_has_the_same_path_without_the_spindle(plate):
    r = cut(plate)

    def xy(t):
        return re.findall(r"X\S+ Y\S+", t)

    assert xy(r.air) == xy(r.cut)
    assert "M3 " not in r.air and simulate.parse(r.air).bounds[4] > 3


def test_pen_drawing_is_the_true_shape(plate):
    part, _ = drawing.load(plate)
    text = cut(plate).draw
    r = simulate.check_drawing(text, part)
    assert r.ok and not r.spindle and r.bounds[:5] == pytest.approx((-22, 22, -22, 22, 0))
    mirrored = re.sub(r"X(-?[\d.]+)", lambda m: f"X{-float(m[1]):.3f}", text)
    assert "not the shape" in " ".join(simulate.check_drawing(mirrored, part).errors)


def test_lines_and_arcs_join_to_one_outline():
    def draw(m):
        m.add_line((0, 0), (40, 0))
        m.add_line((40, 30), (40, 0))
        m.add_arc((20, 30), 20, 0, 180)
        m.add_line((0, 30), (0, 0))

    part, _ = drawing.load(dxf(draw))
    assert part.bounds == pytest.approx((-20, -25, 20, 25), abs=0.01)


def test_inches_become_mm():
    part, notes = drawing.load(dxf(lambda m: square(m, 2), unit=1))
    assert part.bounds[2] == pytest.approx(25.4)
    assert "check the size" in " ".join(notes)


def test_cut_layer_wins_and_the_rest_is_reported():
    def draw(m):
        square(m, layer="CUT")
        m.add_circle((0, 0), 2, dxfattribs={"layer": "THREAD_INFO_NOT_CUT"})

    part, notes = drawing.load(dxf(draw))
    assert not part.interiors and "THREAD_INFO_NOT_CUT" in notes[0]


def test_corner_zero(plate):
    part, _ = drawing.load(plate, zero="corner")
    assert part.bounds[:2] == pytest.approx((0, 0))


def two_parts(m):
    square(m)
    m.add_circle((100, 0), 5)


def island(m):
    square(m)
    m.add_circle((0, 0), 10)
    m.add_circle((0, 0), 5)


def open_line(m):
    square(m)
    m.add_line((0, 0), (5, 0))


@pytest.mark.parametrize("draw, message", [
    (two_parts, "more than one part"), (island, "lies inside another"), (open_line, "not closed"),
    (lambda m: None, "no closed shapes"),
])
def test_bad_drawings_are_refused(draw, message):
    with pytest.raises(drawing.DrawingError, match=message):
        drawing.load(dxf(draw))


def test_a_file_that_is_no_dxf_is_refused():
    with pytest.raises(drawing.DrawingError):
        drawing.load(b"hello")


def test_cutter_too_big_for_a_hole(plate):
    with pytest.raises(cam.CamError, match="does not fit"):
        cut(plate, cutter=4)


@pytest.mark.parametrize("values", [
    dict(thickness=0), dict(thickness=float("nan")), dict(cutter=-1), dict(depth=1.5), dict(thickness=30),
])
def test_impossible_values_are_refused(plate, values):
    with pytest.raises(cam.CamError):
        cut(plate, **values)


def test_sharp_corners_give_a_note():
    def draw(m):
        square(m)
        square(m, 20)

    assert "sharp corners" in " ".join(cut(dxf(draw)).notes)


@pytest.mark.parametrize("radius", [1.05, 1.9, 3, 4.5, 6, 9])
def test_holes_of_every_size_leave_nothing_loose(radius):
    def draw(m):
        square(m)
        m.add_circle((0, 0), radius)

    cut(dxf(draw))


# The checker must catch faults: each test breaks a good program.

def test_checker_accepts_the_good_program(checked):
    assert errors(*checked) == ""


def test_checker_finds_a_shifted_path(checked):
    text, part = checked
    moved = re.sub(r"X(-?[\d.]+)", lambda m: f"X{float(m[1]) + 0.1:.3f}", text)
    assert "into the part" in errors(moved, part)


def test_checker_finds_a_wrong_cutter(checked):
    assert "into the part" in errors(*checked, cutter=2.2)
    assert "stays on the part" in errors(*checked, cutter=1.8)


def test_checker_finds_missing_tabs(checked):
    text, part = checked
    assert "comes loose" in errors(text.replace("Z-4.500", "Z-6.300"), part)


def test_checker_finds_too_deep(checked):
    assert "too deep" in errors(*checked, thickness=5)


def test_checker_finds_a_missing_hole(checked):
    text, part = checked
    start = text.index("(OPENING")
    assert "stays on the part" in errors(text[:start] + text[text.index("(OPENING", start + 1):], part)


@pytest.mark.parametrize("old, new, message", [
    ("M3 S10000", "", "spindle off"),
    ("G0 Z5.000\n(", "G0 Z0.700\n(", "too low"),
    ("G4 P5", "G28 X1", "does not allow"),
    ("G4 P5", "G2 X9 Y1 I1 F100", "no clear centre"),
    ("G4 P5", "$H", "cannot read"),
    ("G21 ", "", "units and mode"),
    ("M5\nG0 Z15.000\nG0 X0 Y0\nM30", "G0 Z15.000", "stop the spindle"),
])
def test_checker_finds_bad_programs(checked, old, new, message):
    text, part = checked
    assert old in text
    assert message in errors(text.replace(old, new), part)


@pytest.mark.parametrize("word, side", [("G2", 1), ("G3", -1)])
def test_arcs_go_the_right_way(word, side):
    text = f"G21 G90 G94 G17 G54\nG0 Z5\nG0 X-10 Y0\n{word} X10 Y0 I10 J0 F100 ; half a circle\nM30\n"
    r = simulate.parse(text)
    assert r.ok and r.bounds[1] == 10
    assert max(side * m.b[1] for m in r.moves) == pytest.approx(10, abs=0.05)
    assert min(side * m.b[1] for m in r.moves) == pytest.approx(0, abs=1e-6)


def test_full_circle_helix():
    r = simulate.parse("G21 G90 G94 G17 G54\nG0 Z5\nG0 X5 Y0\ng3 x5 y0 z3 i-5 j0 f100\nM2\n")
    assert r.ok and r.bounds[:5] == pytest.approx((-5, 5, -5, 5, 3), abs=0.02)
