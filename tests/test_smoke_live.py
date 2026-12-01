"""scripts/smoke_live.py: the read-only post-deploy check passes on a healthy service and names what failed
on a broken one. A local stub stands in for the service; nothing leaves the machine."""
from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

spec = importlib.util.spec_from_file_location("smoke_live", Path(__file__).parent.parent / "scripts" / "smoke_live.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def _serve(commit: str, protected_status: int):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                code, body = 200, json.dumps({"status": "ok", "commit": commit})
            elif self.path == "/api/v1/auth/providers":
                code, body = 200, "[]"
            else:
                code, body = protected_status, "{}"
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_a_healthy_service_passes_and_the_commit_is_matched():
    srv, url = _serve("abc1234def", 401)
    try:
        results = smoke.run(url, "abc1234", None)
    finally:
        srv.shutdown()
    assert all(ok for ok, _ in results), results


def test_a_wrong_commit_and_an_open_route_each_fail_with_a_reason():
    srv, url = _serve("abc1234def", 200)             # protected routes answering 200 unsigned is a leak
    try:
        results = smoke.run(url, "ffffff0", None)
    finally:
        srv.shutdown()
    failed = [line for ok, line in results if not ok]
    assert any("commit" in l for l in failed)
    assert sum("unsigned -> 200" in l for l in failed) == len(smoke.PROTECTED)


def test_an_unreachable_service_is_one_failed_line_not_a_crash():
    results = smoke.run("http://127.0.0.1:9", None, None)
    assert results and not results[0][0] and "unreachable" in results[0][1]
