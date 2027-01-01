import base64
import json
import threading
from http.client import HTTPConnection

import pytest

from dxf_to_cnc import web


@pytest.fixture
def ask():
    s = web.server(0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(method, path, body=None, **headers):
        c = HTTPConnection("127.0.0.1", s.server_port)
        c.request(method, path, body, {"Content-Type": "application/json", **headers})
        r = c.getresponse()
        return r.status, r.read()

    yield call
    s.shutdown()
    s.server_close()


def job(plate, **k):
    return json.dumps({"dxf": base64.b64encode(plate).decode(), "name": "p", "material": "mdf", "thickness": 6,
                       "cutter": 2, "zero": "centre", **k})


def test_page_and_programs(ask, plate):
    assert ask("GET", "/")[0] == 200
    code, body = ask("POST", "/make", job(plate))
    r = json.loads(body)
    assert code == 200 and "M30" in r["cut"] and len(r["draw_track"]["moves"]) > 50


def test_a_problem_is_explained(ask, plate):
    code, body = ask("POST", "/make", job(plate, cutter=5))
    assert code == 400 and "does not fit" in json.loads(body)["error"]


def test_other_sites_are_refused(ask, plate):
    assert ask("GET", "/", Host="evil.example")[0] == 404
    assert ask("POST", "/make", job(plate), Host="evil.example")[0] == 404
    assert ask("POST", "/make", job(plate), **{"Content-Type": "text/plain"})[0] == 404


def test_machine_panel_is_local_and_explains_problems(ask):
    assert ask("GET", "/machine")[0] == 200
    assert ask("GET", "/machine", Host="evil.example")[0] == 404
    code, body = ask("POST", "/machine", json.dumps({"do": "jog", "axis": "X", "mm": 1}))
    assert code == 400 and "Connect" in json.loads(body)["error"]
    assert ask("POST", "/machine", json.dumps({"do": "home"}), **{"Content-Type": "text/plain"})[0] == 404
