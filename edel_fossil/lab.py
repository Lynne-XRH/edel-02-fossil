"""Stateless loopback-only HTTP lab. Decoding never receives a source copy."""
import base64
import binascii
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .capsule import MAX_DATA, MAX_FILE, Refused, digest, encode, restore, unpack
from .matrix import damage, metrics, printable, summarize

STATIC = Path(__file__).with_name("static")
ROUTES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/mark.svg": ("mark.svg", "image/svg+xml")}
LIMIT = 2_000_000
SLOTS = threading.BoundedSemaphore(2)


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def unb64(value, limit=MAX_FILE):
    if not isinstance(value, str) or len(value) > 4 * ((limit + 2) // 3):
        raise ValueError("data_limit")
    raw = base64.b64decode(value, validate=True)
    if len(raw) > limit:
        raise ValueError("data_limit")
    return raw


def snapshot(cap, baseline=None, wire=None):
    return {"capsule": b64(cap.pack() if wire is None else wire), "body": b64(cap.body),
            "s": cap.s, "size": cap.size, "sha256": cap.checksum,
            "header": cap.bootstrap.decode("ascii"), "intact": list(cap.intact),
            "stats": metrics(cap, baseline)}


def api(path, params):
    if not isinstance(params, dict):
        raise ValueError("bad_request")
    if path == "/api/compile":
        cap = encode(unb64(params["data"], MAX_DATA))
        return snapshot(cap, cap.body)
    if path not in {"/api/inspect", "/api/damage", "/api/restore", "/api/svg"}:
        raise ValueError("bad_request")
    wire = unb64(params["capsule"])
    cap = unpack(wire)
    if path == "/api/inspect":
        return snapshot(cap, wire=wire)
    if path == "/api/damage":
        baseline = unb64(params["baseline"]) if "baseline" in params else None
        changed = damage(cap, params["kind"], params.get("cells", []))
        return snapshot(changed, baseline)
    if set(params) != {"capsule"}:
        raise ValueError("capsule_only")
    if path == "/api/svg":
        return printable(cap)
    result = restore(cap)
    erased = [0] * cap.blocks
    for i in cap.holes:
        erased[i % cap.blocks] += 1
    return {"data": b64(result.data), "sha256": digest(result.data),
            "stats": summarize(erased, result.errors)}


class Handler(BaseHTTPRequestHandler):
    server_version = "Fossil/0.1"

    def log_message(self, *args):
        pass  # Local archives do not belong in a request log.

    def reply(self, code, data, content_type="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' "
                         "'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        hosts = {f"{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in hosts and (origin is None or origin == f"http://{host}")

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "local_only"})
        route = ROUTES.get(urlsplit(self.path).path)
        if not route:
            return self.reply(404, {"error": "not_found"})
        name, mime = route
        self.reply(200, (STATIC / name).read_bytes(), mime)

    def do_POST(self):
        if not self.allowed() or self.headers.get_content_type() != "application/json":
            return self.reply(403, {"error": "local_only"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= LIMIT:
                return self.reply(413, {"error": "data_limit"})
            with SLOTS:
                data = json.loads(self.rfile.read(n))
                result = api(self.path, data)
        except Refused as exc:
            return self.reply(422, {"error": exc.reason, "blocks": exc.blocks})
        except (ValueError, binascii.Error, TypeError, KeyError, RecursionError):
            return self.reply(400, {"error": "bad_request"})
        if isinstance(result, bytes):
            self.reply(200, result, "image/svg+xml")
        else:
            self.reply(200, result)


def serve(port=0, launch=True):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        url = f"http://127.0.0.1:{http.server_port}/"
        print(f"edel-02-fossil  ·  {url}  ·  Ctrl+C 停止", flush=True)
        if launch:
            threading.Timer(0.35, webbrowser.open, args=(url,)).start()
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
