"""Account storage, password rules, lockout, signed sessions and the rate limiter, tested below the HTTP layer."""

from time import time

import pytest

from api.security import SESSION_SECONDS, RateLimit, Sessions
from services.accounts import LOCKOUT_SECONDS, MAX_FAILED_LOGINS, AccountStore, password_problem

STRONG = "relief-2026-ops"


@pytest.fixture
def accounts() -> AccountStore:
    store = AccountStore()
    store.create("Asha@Relief.org", "Asha", "operator", STRONG)
    return store


@pytest.mark.parametrize(
    ("password", "problem"),
    [
        ("short1", "at least"),
        ("onlyletterslong", "Mix letters"),
        ("123456789012", "Mix letters"),
        (STRONG, None),
    ],
    ids=["too-short", "letters-only", "digits-only", "strong"],
)
def test_password_rules(password, problem):
    found = password_problem(password)
    assert (found is None) if problem is None else (problem in found)


def test_accounts_store_hashes_and_normalises_email(accounts):
    assert accounts.get("asha@relief.org").email == "asha@relief.org"
    assert accounts.verify("ASHA@relief.org", STRONG).role == "operator"
    row = accounts.db.execute("SELECT hash FROM users").fetchone()
    assert STRONG.encode() not in row[0]
    with pytest.raises(ValueError, match="already exists"):
        accounts.create("asha@relief.org", "Copy", "viewer", STRONG)
    with pytest.raises(ValueError, match="Unknown role"):
        accounts.create("new@relief.org", "New", "superuser", STRONG)  # type: ignore[arg-type]


def test_unknown_emails_and_wrong_passwords_get_the_same_message(accounts):
    with pytest.raises(PermissionError) as unknown:
        accounts.verify("nobody@relief.org", STRONG)
    with pytest.raises(PermissionError) as wrong:
        accounts.verify("asha@relief.org", "wrong-password-1")
    assert str(unknown.value) == str(wrong.value)


def test_repeated_failures_lock_the_account_even_for_the_right_password(accounts, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr("services.accounts.time", lambda: clock[0])
    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(PermissionError):
            accounts.verify("asha@relief.org", "wrong-password-1")
    with pytest.raises(PermissionError, match="Too many"):
        accounts.verify("asha@relief.org", STRONG)
    clock[0] += LOCKOUT_SECONDS + 1
    assert accounts.verify("asha@relief.org", STRONG).email == "asha@relief.org"


def test_roles_change_and_accounts_delete(accounts):
    assert accounts.set_role("asha@relief.org", "admin").role == "admin"
    accounts.delete("asha@relief.org")
    assert accounts.get("asha@relief.org") is None
    assert accounts.count() == 0
    with pytest.raises(KeyError):
        accounts.delete("asha@relief.org")
    with pytest.raises(KeyError):
        accounts.set_role("asha@relief.org", "viewer")


def test_session_tokens_are_signed_expire_and_can_be_revoked(monkeypatch):
    sessions = Sessions("x" * 32)
    token = sessions.issue("asha@relief.org")
    assert sessions.read(token)["sub"] == "asha@relief.org"
    body, _, signature = token.partition(".")
    assert sessions.read(body + "." + signature[::-1]) is None
    assert sessions.read("not-a-token") is None
    assert Sessions("y" * 32).read(token) is None  # another secret cannot read it
    sessions.revoke(token)
    assert sessions.read(token) is None
    later = sessions.issue("asha@relief.org")
    expired = time() + SESSION_SECONDS + 1
    monkeypatch.setattr("api.security.time", lambda: expired)
    assert sessions.read(later) is None


def test_rate_limit_counts_per_client_and_caps_each_window(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("api.security.monotonic", lambda: clock[0])
    limit = RateLimit(maximum=2)
    assert limit.allow("a") and limit.allow("a")
    assert not limit.allow("a")
    assert limit.allow("b")
    clock[0] += 61
    assert limit.allow("a")
