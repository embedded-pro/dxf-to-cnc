"""A page on this computer only: DXF in, programs out, and a panel that moves the machine with the spindle locked off."""
import base64
import html
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import grbl, service
from .control import Control

LIMIT = 10_000_000
PAGE = Path(__file__).with_name("page.html")
PLAYER = Path(__file__).with_name("player.js")


def player_page(name, track):
    """One file that plays a program without a server."""
    data = json.dumps(track, separators=(",", ":")).replace("<", "\\u003c")
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{html.escape(name)}</title><style>'
            "body{font:16px system-ui,sans-serif;margin:24px auto;max-width:1000px;padding:0 16px}"
            "canvas{width:100%;max-height:75vh;object-fit:contain}.bar{display:flex;gap:10px;margin:10px 0}.bar input{flex:1}"
            f"button,select{{font:inherit;padding:8px 14px}}</style><h1>{html.escape(name)}</h1><div id=p></div>"
            f"<script>{PLAYER.read_text(encoding='utf-8')}\nplayer(document.getElementById('p'),{data})</script></html>")


class Handler(BaseHTTPRequestHandler):
    control = None

    def _local(self):
        # A foreign page can reach this port through a DNS name of its own: accept local names only.
        return self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

    def _reply(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data):
        self._reply(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        if self._local() and self.path == "/":
            self._reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self._local() and self.path == "/machine":
            self._json(200, self.control.state())
        elif self._local() and self.path == "/player.js":
            self._reply(200, PLAYER.read_bytes(), "text/javascript; charset=utf-8")
        else:
            self._reply(404, b"Not found", "text/plain")

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not self._local() or self.path not in ("/make", "/machine") or self.headers.get("Content-Type") != "application/json":
            return self._json(404, {"error": "Not found"})
        if not 0 < size <= LIMIT:
            return self._json(413, {"error": "The file is larger than 7 MB."})
        try:
            q = json.loads(self.rfile.read(size))
        except ValueError:
            return self._json(400, {"error": "Not readable."})
        if self.path == "/machine":
            return self._machine(q)
        try:
            changes = {k: float(q[k]) for k in ("feed", "plunge", "depth") if q.get(k)}
            r = service.make(base64.b64decode(q["dxf"]), str(q["name"]), str(q["material"]), float(q["thickness"]),
                             float(q["cutter"]), str(q["zero"]), **changes)
        except (KeyError, TypeError) as e:
            return self._json(400, {"error": f"A value is missing: {e}"})
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        self._json(200, dict(width=r.size[0], height=r.size[1], minutes=r.minutes, air=r.air, cut=r.cut, draw=r.draw,
                             svg=r.svg, track=r.track, notes=r.notes))

    def _machine(self, q):
        try:
            self.control.do(str(q.get("do")), q)
        except (grbl.MachineError, ValueError, TypeError) as e:
            return self._json(400, {"error": str(e)})
        self._json(200, {})

    def log_message(self, *args):
        pass


def server(port, control=None):
    handler = type("PageHandler", (Handler,), {"control": control or Control()})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve(port):
    s = server(port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Open {url}  (Ctrl+C ends)")
    webbrowser.open(url)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
