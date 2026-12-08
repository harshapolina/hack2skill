"""tools/smoke.py against a stand-in server: it passes a healthy server and catches missing headers and leaks.

CI also runs the script against the real application (see .github/workflows/ci.yml).
"""

import importlib.util
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("smoke", ROOT / "tools" / "smoke.py")
assert spec and spec.loader
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

HEADERS = dict.fromkeys(smoke.SECURITY_HEADERS, "set")
MISSION = {
    "orders": [{"status": "awaiting_approval"}],
    "reasoning": [{"agent": name} for name in smoke.AGENTS],
}


class FakeServer(BaseHTTPRequestHandler):
    """Answers like a ReliefNet server; each test bends one behaviour to make a check fail."""

    behaviour: dict = {}  # noqa: RUF012 - replaced per test by make_handler

    def log_message(self, *args) -> None:  # keep test output quiet
        pass

    def reply(self, status: int, body: object, content_type: str = "application/json") -> None:
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        for name, value in HEADERS.items():
            if name not in self.behaviour.get("missing", ()):
                self.send_header(name, value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self.reply(200, {"status": "ok", "mode": self.behaviour.get("mode", "mock")})
        elif self.path == "/":
            self.reply(200, "<!doctype html><html lang=en></html>", "text/html")
        else:
            self.reply(404, {"detail": self.behaviour.get("detail", "Mission not found.")})

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        body = self.rfile.read(length)
        if length > 32768:
            self.reply(413, {"detail": "Body size limit is 32 KB."})
        elif self.headers["Content-Type"] != "application/json":
            self.reply(415, {"detail": "Expected JSON."})
        elif self.path == "/api/demo":
            self.reply(200, self.behaviour.get("mission", MISSION))
        elif "x" in json.loads(body):
            self.reply(422, {"detail": "Extra inputs are not permitted"})
        else:
            self.reply(200, {})


def make_handler(behaviour: dict) -> type[BaseHTTPRequestHandler]:
    return type("Handler", (FakeServer,), {"behaviour": behaviour})


@pytest.fixture
def server() -> Iterator[tuple[str, dict]]:
    behaviour: dict = {}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(behaviour))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", behaviour
    httpd.shutdown()
    httpd.server_close()


def failures(base: str) -> list[str]:
    return [check.name for check in smoke.run(base) if not check.passed]


def test_a_healthy_mock_server_passes_every_check(server, capsys):
    base, _ = server
    assert failures(base) == []
    assert smoke.main([base + "/"]) == 0
    assert capsys.readouterr().out.strip().endswith("checks passed")


def test_missing_security_headers_fail(server):
    base, behaviour = server
    behaviour["missing"] = ("content-security-policy",)
    assert failures(base) == ["header content-security-policy"]
    assert smoke.main([base]) == 1


def test_stack_traces_in_error_bodies_fail(server):
    base, behaviour = server
    behaviour["detail"] = 'Traceback (most recent call last): File "api/routes.py"'
    assert failures(base) == ["errors leak no internals"]


def test_a_plan_that_skips_approval_or_an_agent_fails(server):
    base, behaviour = server
    behaviour["mission"] = {"orders": [{"status": "dispatched"}], "reasoning": [{"agent": "Coordinator"}]}
    assert failures(base) == ["every order waits for approval", "all seven agents explain their work"]


def test_live_servers_are_not_sent_a_demo_plan(server):
    base, behaviour = server
    behaviour["mode"] = "live"
    behaviour["mission"] = {}  # would fail if the demo endpoint were called
    assert failures(base) == []
