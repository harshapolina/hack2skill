import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.config import Settings
from services.accounts import AccountStore
from services.reasoning import RULES_ENGINE, FallbackReasoning, MockReasoning

PASSWORD = "ReliefNet-2026"  # noqa: S105 - demo account
AGENTS = ["Coordinator", "Demand", "Weather & Hazard", "Inventory", "Fleet", "Route", "Dispatch"]


def app():
    return create_app(Settings(True, "reliefnet-demo", "scheduler", "", ""))


def login(test, email, password=PASSWORD):
    return test.post("/api/auth/login", json={"email": email, "password": password})


def test_dashboard_requires_sign_in_and_sets_a_safe_cookie():
    test = TestClient(app())
    assert test.post("/api/demo", json={}).status_code == 401
    assert test.get("/api/auth/me").json() == {"user": None}
    response = login(test, "operator@reliefnet.demo")
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert test.get("/api/auth/me").json()["user"]["role"] == "operator"
    assert test.post("/api/demo", json={}).status_code == 200


def test_sign_out_revokes_the_token():
    test = TestClient(app())
    login(test, "operator@reliefnet.demo")
    token = test.cookies.get("reliefnet_session")
    test.post("/api/auth/logout", json={})
    test.cookies.set("reliefnet_session", token)
    assert test.post("/api/demo", json={}).status_code == 401


def test_wrong_passwords_lock_the_account():
    test = TestClient(app())
    for _ in range(5):
        assert login(test, "viewer@reliefnet.demo", "wrong-password-1").status_code == 401
    locked = login(test, "viewer@reliefnet.demo")
    assert locked.status_code == 401 and "Too many" in locked.json()["detail"]
    assert login(test, "nobody@reliefnet.demo").json()["detail"] == "Email or password is incorrect."


def test_roles_limit_what_each_account_can_do():
    shared = app()
    operator = TestClient(shared)
    login(operator, "operator@reliefnet.demo")
    mission = operator.post("/api/demo", json={}).json()
    viewer = TestClient(shared)
    login(viewer, "viewer@reliefnet.demo")
    assert viewer.get(f"/api/missions/{mission['id']}").status_code == 200
    assert viewer.get("/api/missions/current").json()["mission"]["id"] == mission["id"]
    assert viewer.post("/api/tick", json={"mission_id": mission["id"]}).status_code == 403
    assert viewer.post("/api/requests", json={"text": "10 people need water", "address": "Ward 4"}).status_code == 403
    assert operator.get("/api/users").status_code == 403
    admin = TestClient(shared)
    login(admin, "admin@reliefnet.demo")
    created = admin.post("/api/users", json={"email": "Field@Example.org", "name": "Field lead", "role": "operator",
                                             "password": "Strong-pass-42"})
    assert created.json()["user"] == {"email": "field@example.org", "name": "Field lead", "role": "operator"}
    assert admin.post("/api/users", json={"email": "weak@example.org", "name": "Weak", "role": "viewer",
                                          "password": "aaaaaaaaaa"}).status_code == 422
    assert admin.post("/api/users/admin@reliefnet.demo/role", json={"role": "viewer"}).status_code == 409
    assert admin.post("/api/users/field@example.org/role", json={"role": "viewer"}).json()["user"]["role"] == "viewer"
    assert "field@example.org" in {user["email"] for user in admin.get("/api/users").json()["users"]}


def test_passwords_are_hashed():
    store = AccountStore()
    store.create("a@example.org", "A", "viewer", "Correct-horse-9")
    salt, digest = store.db.execute("SELECT salt, hash FROM users").fetchone()
    assert b"Correct-horse-9" not in digest and len(salt) == 16
    with pytest.raises(PermissionError):
        store.verify("a@example.org", "wrong-one-9")
    assert store.verify("A@example.org", "Correct-horse-9").role == "viewer"


def test_every_agent_explains_its_work_and_orders_keep_a_delivery_log():
    test = TestClient(app())
    login(test, "operator@reliefnet.demo")
    mission = test.post("/api/requests", json={"text": "Flood: 45 people need water, food and medicine",
                                               "location": {"lat": 17.401, "lon": 78.556}}).json()
    assert [card["agent"] for card in mission["reasoning"]] == AGENTS
    assert all(card["steps"] and card["output"] for card in mission["reasoning"])
    demand = next(card for card in mission["reasoning"] if card["agent"] == "Demand")
    assert any("Water = 135" in step for step in demand["steps"])
    order = mission["orders"][0]
    assert order["assignment"]["why"]["candidates"][0]["chosen"] is True
    assert "shortest total trip" in order["assignment"]["why"]["reason"]
    approved = test.post(f"/api/missions/{mission['id']}/orders/{order['id']}/approve",
                         json={"revision": mission["revision"], "confirmed": True}).json()
    for _ in range(4):
        approved = test.post("/api/tick", json={"mission_id": mission["id"]}).json()
    events = [entry["event"] for entry in approved["orders"][0]["timeline"]]
    assert events[0].startswith("Planned") and events[-1].startswith("Arrived")
    assert events[1].startswith("Operator approved (operator@reliefnet.demo)")


class Broken(MockReasoning):
    engine = "gemini-test"

    async def extract(self, text):
        raise TimeoutError

    async def explain(self, facts):
        raise TimeoutError


@pytest.mark.asyncio
async def test_gemini_failures_fall_back_to_rules():
    reasoning = FallbackReasoning(Broken(), MockReasoning())
    parsed, engine = await reasoning.extract_traced("20 people need water")
    assert parsed.people == 20 and engine.startswith(RULES_ENGINE)
    _, engine = await reasoning.explain_traced([])
    assert "Gemini unavailable" in engine


def test_admins_can_switch_gemini_on_and_off(monkeypatch):
    async def accepted(reasoning):
        return reasoning.key == "A" * 39

    monkeypatch.setattr("api.auth.gemini_accepts", accepted)
    shared = app()
    operator = TestClient(shared)
    login(operator, "operator@reliefnet.demo")
    assert operator.post("/api/ai/gemini", json={"key": "A" * 39}).status_code == 403
    admin = TestClient(shared)
    login(admin, "admin@reliefnet.demo")
    assert admin.post("/api/ai/gemini", json={"key": "not a key"}).status_code == 422
    assert admin.post("/api/ai/gemini", json={"key": "B" * 39}).json()["detail"].startswith("Google rejected")
    assert "Gemini API" in admin.post("/api/ai/gemini", json={"key": "A" * 39}).json()["engine"]
    assert "Gemini API" in admin.get("/api/config").json()["gemini"]
    assert admin.post("/api/ai/gemini", json={"key": ""}).json()["engine"] == RULES_ENGINE
