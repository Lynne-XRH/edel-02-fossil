import base64
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest

from edel_fossil.__main__ import main
from edel_fossil.capsule import Refused, decode, encode
from edel_fossil.lab import Handler, api, b64
from edel_fossil.matrix import damage


def test_cli_files_and_no_path_on_failure(tmp_path):
    source = tmp_path / "archive.bin"
    source.write_bytes(b"\x00\xff\xe0" + bytes(range(255)))
    packed, output = tmp_path / "a.fossil", tmp_path / "output"
    assert main(["encode", str(source), str(packed)]) == 0
    assert main(["decode", str(packed), str(output)]) == 0
    assert output.read_bytes() == source.read_bytes()
    assert main(["decode", str(packed), str(output)]) == 1
    assert main(["inspect", str(packed)]) == 0
    assert main(["svg", str(packed), str(tmp_path / "page.svg")]) == 0
    packed.write_bytes(damage(encode(b"secret"), "excess").pack())
    missing = tmp_path / "must-not-exist"
    assert main(["decode", str(packed), str(missing)]) == 2
    assert not missing.exists()
    assert main(["svg", str(packed), str(missing)]) == 2
    assert not missing.exists()


def test_restoration_api_rejects_source_or_baseline():
    snapshot = api("/api/compile", {"data": b64(b"Hello")})
    with pytest.raises(ValueError, match="capsule_only"):
        api("/api/restore", {"capsule": snapshot["capsule"], "baseline": snapshot["body"]})
    with pytest.raises(ValueError, match="capsule_only"):
        api("/api/restore", {"capsule": snapshot["capsule"], "data": b64(b"Hello")})


def test_brush_is_real_and_persistent():
    raw = b"Hello"
    start = api("/api/compile", {"data": b64(raw)})
    params = {"capsule": start["capsule"], "kind": "brush", "cells": [0, 1, 1, 2],
              "baseline": start["body"]}
    damaged = api("/api/damage", params)
    assert damaged["stats"]["erased"] == 3
    assert base64.b64decode(damaged["body"])[8] == 255
    assert damaged["capsule"] != start["capsule"]
    assert decode(base64.b64decode(damaged["capsule"])) == raw
    with pytest.raises(ValueError):
        api("/api/damage", dict(params, cells=[-1]))


def test_loopback_roundtrip_and_refusal_http():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            def call(path, data=None, status=200, headers=None):
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=8)
                headers = {"Content-Type": "application/json", **(headers or {})}
                request = json.dumps(data) if data is not None else None
                client.request("POST" if data is not None else "GET", path, request, headers)
                response = client.getresponse()
                body = response.read()
                client.close()
                assert response.status == status
                assert response.getheader("Cache-Control") == "no-store"
                return json.loads(body) if "application/json" in response.getheader("Content-Type") else body

            assert "数字石碑实验室".encode() in call("/")
            for path in ("/style.css", "/mark.svg", "/app.js"):
                assert call(path)
            call("/", status=403, headers={"Host": "elsewhere"})
            call("/api/compile", {}, 403, {"Origin": "https://elsewhere.invalid"})
            call("/api/compile", {"data": "!!!!"}, 400)
            call("/api/inspect", {"capsule": "AA=="}, 422)
            raw = "只用石碑还原".encode()
            pristine = call("/api/compile", {"data": b64(raw)})
            s = pristine
            for kind in ("corner", "rot"):
                s = call("/api/damage", {"kind": kind, "capsule": s["capsule"],
                                       "baseline": pristine["body"]})
                assert s["stats"]["margin"] >= 0
            saved = {"capsule": s["capsule"]}
            assert call("/api/inspect", saved)["stats"]["errors"] is None
            assert call("/api/restore", saved)["data"] == b64(raw)
            assert call("/api/svg", saved).startswith(b"<svg")
            broken = call("/api/damage", {"kind": "excess", **saved})
            for path in ("/api/restore", "/api/svg"):
                reject = call(path, {"capsule": broken["capsule"]}, 422)
                assert set(reject) == {"error", "blocks"}
                assert reject["error"] == "blocks_failed" and len(reject["blocks"]) == 8
        finally:
            server.shutdown()
            thread.join(timeout=2)


@pytest.mark.parametrize("bad", [b"not a capsule", b"", bytes(11256)])
def test_unparseable_archives_never_expose_bytes(bad):
    with pytest.raises(Refused):
        api("/api/restore", {"capsule": b64(bad)})
