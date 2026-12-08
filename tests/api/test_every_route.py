"""Every API route: who may call it, input validation, missing records, request limits and response hygiene."""

import json

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings

PASSWORD = "ReliefNet-2026"
OPERATOR_KEY = "operator-key-for-tests-0123456789"
SCHEDULER_KEY = "scheduler-key-for-tests-0123456789"
SECRETS = (OPERATOR_KEY, SCHEDULER_KEY, "Strong-pass-42")  # the shared demo password is public by design
MISSING = "0" * 32

# (method, path, valid body, lowest role allowed). {mid} and {oid} are filled from a live demo mission.
ROUTES = [
    ("GET", "/api/users", None, "admin"),
    (
        "POST",
        "/api/users",
        {"email": "new@example.org", "name": "New", "role": "viewer", "password": "Strong-pass-42"},
        "admin",
    ),
    ("POST", "/api/users/viewer@reliefnet.demo/role", {"role": "viewer"}, "admin"),
    ("POST", "/api/users/nobody@example.org/delete", {}, "admin"),
    ("POST", "/api/ai/gemini", {"key": ""}, "admin"),
    ("POST", "/api/autopilot", {"enabled": False}, "operator"),
    ("POST", "/api/demo", {}, "operator"),
    ("POST", "/api/requests", {"text": "20 people need water", "location": {"lat": 17.40, "lon": 78.55}}, "operator"),
    ("POST", "/api/simulate/flood", {"mission_id": None}, "operator"),
    (
        "POST",
        "/api/missions/{mid}/hazards",
        {"id": "h1", "center": {"lat": 17.4, "lon": 78.5}, "radius_m": 200},
        "operator",
    ),
    ("GET", "/api/missions/current", None, "viewer"),
    ("GET", "/api/missions/{mid}", None, "viewer"),
    ("POST", "/api/missions/{mid}/orders/{oid}/approve", {"revision": 1, "confirmed": True}, "operator"),
    ("POST", "/api/missions/{mid}/orders/{oid}/reject", {"revision": 1, "confirmed": True}, "operator"),
    ("POST", "/api/missions/{mid}/orders/{oid}/handoff", {"revision": 1, "confirmed": True}, "operator"),
    ("POST", "/api/tick", {"mission_id": "{mid}"}, "operator"),
    ("GET", "/api/live/field", None, "operator"),
    ("POST", "/api/live/location", {"address": "Uppal"}, "operator"),
    (
        "POST",
        "/api/live/warehouses",
        {"id": "W9", "name": "Depot", "address": "Uppal", "stock": {"Water": 5}},
        "operator",
    ),
    ("POST", "/api/live/vehicles", {"id": "V9", "capacity": 5}, "operator"),
    ("POST", "/api/live/vehicles/V9/driver-link", {}, "operator"),
]
RANK = {"viewer": 1, "operator": 2, "admin": 3}
PUBLIC = [("GET", "/api/auth/me"), ("GET", "/api/config"), ("GET", "/healthz"), ("GET", "/"), ("GET", "/driver")]
BODY_ROUTES = [(method, path, body) for method, path, body, _ in ROUTES if body]


@pytest.fixture(scope="module")
def app():
    return create_app(Settings(True, OPERATOR_KEY, SCHEDULER_KEY, "", ""), maximum=100000)


def signed_in(app, role=None):
    client = TestClient(app)
    if role:
        response = client.post("/api/auth/login", json={"email": f"{role}@reliefnet.demo", "password": PASSWORD})
        assert response.status_code == 200
    return client


@pytest.fixture(scope="module")
def mission(app):
    return signed_in(app, "operator").post("/api/demo", json={}).json()


def fill(text, mission):
    return text.replace("{mid}", mission["id"]).replace("{oid}", mission["orders"][0]["id"])


def call(client, method, path, body, mission):
    payload = json.loads(fill(json.dumps(body), mission)) if body is not None else None
    return client.request(method, fill(path, mission), json=payload)


@pytest.mark.parametrize(("method", "path"), PUBLIC)
def test_public_routes_answer_without_an_account(app, method, path):
    assert signed_in(app).request(method, path).status_code == 200


@pytest.mark.parametrize(("method", "path", "body", "role"), ROUTES)
def test_protected_routes_refuse_anonymous_callers(app, mission, method, path, body, role):
    assert call(signed_in(app), method, path, body, mission).status_code == 401


@pytest.mark.parametrize(("method", "path", "body", "role"), [row for row in ROUTES if row[3] != "viewer"])
def test_roles_below_the_requirement_get_403(app, mission, method, path, body, role):
    for lower in [name for name, rank in RANK.items() if rank < RANK[role]]:
        assert call(signed_in(app, lower), method, path, body, mission).status_code == 403


@pytest.mark.parametrize(("method", "path", "body", "role"), [row for row in ROUTES if "/live/" not in row[1]])
def test_the_required_role_is_let_through(app, mission, method, path, body, role):
    status = call(signed_in(app, role), method, path, body, mission).status_code
    assert status not in {401, 403}
    assert status in {200, 404, 409}  # 404/409 are business answers (unknown user, outdated revision)


@pytest.mark.parametrize(("method", "path", "body"), BODY_ROUTES)
def test_unknown_fields_are_rejected(app, mission, method, path, body):
    response = call(signed_in(app, "admin"), method, path, {**body, "unexpected": 1}, mission)
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/requests", {"text": "x" * 601}),
        ("/api/requests", {"text": "20 people need water", "address": "ab"}),
        ("/api/requests", {"text": "20 people need water", "location": {"lat": 91, "lon": 0}}),
        ("/api/users", {"email": "not-an-email", "name": "N", "role": "viewer", "password": "Strong-pass-42"}),
        ("/api/users", {"email": "a@example.org", "name": "N", "role": "superuser", "password": "Strong-pass-42"}),
        ("/api/ai/gemini", {"key": "k" * 201}),
        ("/api/tick", {"mission_id": "short"}),
        ("/api/autopilot", {"enabled": "yes please"}),
    ],
)
def test_out_of_range_values_are_rejected(app, path, body):
    assert signed_in(app, "admin").post(path, json=body).status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", f"/api/missions/{MISSING}", None),
        ("POST", f"/api/missions/{MISSING}/orders/x/approve", {"revision": 1, "confirmed": True}),
        ("POST", f"/api/missions/{MISSING}/hazards", {"id": "h", "center": {"lat": 17.4, "lon": 78.5}, "radius_m": 9}),
        ("POST", "/api/tick", {"mission_id": MISSING}),
        ("POST", "/api/users/nobody@example.org/role", {"role": "viewer"}),
        ("POST", "/api/users/nobody@example.org/delete", {}),
    ],
)
def test_missing_records_answer_404(app, mission, method, path, body):
    assert call(signed_in(app, "admin"), method, path, body, mission).status_code == 404


def test_unknown_orders_answer_404(app):
    client = signed_in(app, "operator")
    current = client.post("/api/demo", json={}).json()
    response = client.post(
        f"/api/missions/{current['id']}/orders/no-such-order/approve",
        json={"revision": current["revision"], "confirmed": True},
    )
    assert response.status_code == 404


def test_automation_keys_are_checked(app, mission):
    client = signed_in(app)
    assert client.post("/api/demo", json={}, headers={"X-Operator-Key": "wrong"}).status_code == 401
    assert client.post("/api/demo", json={}, headers={"X-Operator-Key": OPERATOR_KEY}).status_code == 200
    assert client.post("/api/tick", json={}).status_code == 401
    assert client.post("/api/tick", json={}, headers={"X-Operator-Key": OPERATOR_KEY}).status_code == 401
    assert client.post("/api/tick", json={}, headers={"X-Operator-Key": SCHEDULER_KEY}).status_code == 200


def test_live_only_routes_say_so_in_demo_mode(app):
    client = signed_in(app, "operator")
    assert client.get("/api/live/field").status_code == 409
    assert (
        client.post(
            "/api/live/gps", json={"location": {"lat": 17.4, "lon": 78.5}, "accuracy_m": 5, "observed_at": 1}
        ).status_code
        == 409
    )


def test_cross_site_form_posts_are_refused(app):
    client = signed_in(app, "operator")
    form = client.post("/api/demo", content=b"a=1", headers={"Content-Type": "application/x-www-form-urlencoded"})
    plain = client.post("/api/demo", content=b"{}", headers={"Content-Type": "text/plain"})
    assert (form.status_code, plain.status_code) == (415, 415)


def test_oversized_bodies_are_refused(app):
    response = signed_in(app, "operator").post(
        "/api/requests", content=b"{" + b" " * 40000 + b"}", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413


def test_clients_are_rate_limited():
    limited = TestClient(create_app(Settings(True, OPERATOR_KEY, SCHEDULER_KEY, "", ""), maximum=3))
    codes = [limited.get("/api/config").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_no_response_leaks_secrets_hashes_or_stack_traces(app, mission):
    admin = signed_in(app, "admin")
    bodies = [call(admin, method, path, body, mission).text for method, path, body, _ in ROUTES]
    bodies += [admin.request(method, path).text for method, path in PUBLIC if path.startswith("/api")]
    bodies.append(admin.post("/api/requests", json={"text": "boom", "address": "zz"}).text)
    text = "\n".join(bodies)
    for secret in SECRETS:
        assert secret not in text
    for marker in ("Traceback", "salt", '"hash"', "SESSION_SECRET", 'File "'):
        assert marker not in text
