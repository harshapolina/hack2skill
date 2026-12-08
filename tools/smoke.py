"""Check a running ReliefNet server end to end: health, security headers, request guards and a demo plan.

Usage: python tools/smoke.py http://127.0.0.1:8090 [--wait SECONDS]

Exits 0 when every check passes and 1 otherwise, so it can gate a deployment. It uses only the standard library and
sends nothing that changes live records: the demo plan runs only when the server reports mock mode.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

SECURITY_HEADERS = (
    "content-security-policy",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
    "cross-origin-opener-policy",
    "permissions-policy",
)
AGENTS = ("Coordinator", "Demand", "Weather & Hazard", "Inventory", "Fleet", "Route", "Dispatch")
OVERSIZED_BYTES = 40_000
"""Larger than the server's 32 KB body limit."""
UNKNOWN_MISSION = "0" * 32
TIMEOUT_S = 30
LEAK_MARKERS = ("Traceback", 'File "', "scrypt", "OPERATOR_KEY")
HTTP_OK, HTTP_UNAUTHORIZED, HTTP_NOT_FOUND = 200, 401, 404
HTTP_TOO_LARGE, HTTP_UNSUPPORTED, HTTP_INVALID = 413, 415, 422


@dataclass(frozen=True)
class Reply:
    """One HTTP response: status, lower-cased headers and the decoded body."""

    status: int
    headers: dict[str, str]
    body: str

    def json(self) -> Any:
        """Parse the body as JSON, or None when it is not JSON."""
        try:
            return json.loads(self.body)
        except ValueError:
            return None


@dataclass(frozen=True)
class Check:
    """The outcome of one smoke check."""

    name: str
    passed: bool
    detail: str = ""


def call(base: str, path: str, *, body: bytes | None = None, content_type: str = "application/json") -> Reply:
    """Send one request and return the reply, including error statuses."""
    request = urllib.request.Request(base + path, data=body, method="POST" if body is not None else "GET")  # noqa: S310
    if body is not None:
        request.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - URL is the operator's own
            return Reply(response.status, {k.lower(): v for k, v in response.headers.items()}, response.read().decode())
    except urllib.error.HTTPError as error:
        return Reply(error.code, {k.lower(): v for k, v in error.headers.items()}, error.read().decode())


def wait_until_healthy(base: str, seconds: float) -> None:
    """Poll /healthz until the server answers or the time runs out (for freshly started servers)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if call(base, "/healthz").status == HTTP_OK:
                return
        except OSError:
            pass
        time.sleep(0.5)


def _health(base: str) -> tuple[list[Check], str]:
    reply = call(base, "/healthz")
    payload = reply.json() or {}
    mode = str(payload.get("mode", ""))
    return [Check("GET /healthz answers ok", reply.status == HTTP_OK and payload.get("status") == "ok", mode)], mode


def _headers(base: str) -> list[Check]:
    page = call(base, "/")
    checks = [Check("GET / serves the dashboard", page.status == HTTP_OK and "<html" in page.body.lower())]
    return checks + [Check(f"header {name}", name in page.headers) for name in SECURITY_HEADERS]


def _guards(base: str) -> list[Check]:
    form = call(base, "/api/requests", body=b"text=hello", content_type="application/x-www-form-urlencoded")
    oversized = call(base, "/api/requests", body=b"{" + b" " * OVERSIZED_BYTES + b"}")
    unknown = call(base, "/api/requests", body=json.dumps({"text": "40 people need water", "x": 1}).encode())
    missing = call(base, f"/api/missions/{UNKNOWN_MISSION}")
    replies = (form, oversized, unknown, missing)
    return [
        Check("cross-site form POST refused (415)", form.status == HTTP_UNSUPPORTED, str(form.status)),
        Check("oversized body refused (413)", oversized.status == HTTP_TOO_LARGE, str(oversized.status)),
        Check("unknown field refused (422)", unknown.status == HTTP_INVALID, str(unknown.status)),
        Check(
            "unknown mission answers 404 or 401",
            missing.status in {HTTP_NOT_FOUND, HTTP_UNAUTHORIZED},
            str(missing.status),
        ),
        Check("errors leak no internals", not any(marker in r.body for r in replies for marker in LEAK_MARKERS)),
    ]


def _demo(base: str) -> list[Check]:
    reply = call(base, "/api/demo", body=b"{}")
    if reply.status == HTTP_UNAUTHORIZED:
        return [Check("demo plan skipped: sign-in is required", passed=True)]
    mission = reply.json() or {}
    orders, cards = mission.get("orders", []), [card.get("agent") for card in mission.get("reasoning", [])]
    return [
        Check("POST /api/demo plans the seeded mission", reply.status == HTTP_OK and bool(orders), str(reply.status)),
        Check("every order waits for approval", all(o.get("status") == "awaiting_approval" for o in orders)),
        Check("all seven agents explain their work", tuple(cards) == AGENTS, ", ".join(map(str, cards))),
    ]


def run(base: str) -> list[Check]:
    """Run every check against the server at ``base`` (no trailing slash)."""
    health, mode = _health(base)
    checks = health + _headers(base) + _guards(base)
    return checks + (_demo(base) if mode == "mock" else [Check("demo plan skipped: not a mock server", passed=True)])


def main(argv: list[str] | None = None) -> int:
    """Print one line per check and return the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="server origin, for example http://127.0.0.1:8090")
    parser.add_argument("--wait", type=float, default=0, help="seconds to wait for /healthz first")
    args = parser.parse_args(argv)
    base = args.url.rstrip("/")
    if args.wait:
        wait_until_healthy(base, args.wait)
    checks = run(base)
    for check in checks:
        print(f"{'PASS' if check.passed else 'FAIL'}  {check.name}" + (f" ({check.detail})" if check.detail else ""))
    failed = sum(not check.passed for check in checks)
    print(f"{len(checks) - failed}/{len(checks)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
