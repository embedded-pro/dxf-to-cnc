import io

import ezdxf
import pytest


def dxf(draw, unit=4):
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = unit
    draw(doc.modelspace())
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def square(m, size=44, layer="0"):
    h = size / 2
    m.add_lwpolyline([(-h, -h), (h, -h), (h, h), (-h, h)], close=True, dxfattribs={"layer": layer})


@pytest.fixture
def plate():
    def draw(m):
        square(m)
        m.add_circle((0, 0), 12.6)
        m.add_circle((12.7, 12.7), 2.2)
        m.add_circle((-17, 17), 1.65)

    return dxf(draw)
