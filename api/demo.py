"""Demo accounts for mock mode and first-admin bootstrap for live deployments."""

import os

from core.config import Settings
from core.models import Role
from services.accounts import AccountStore

DEMO_ACCOUNTS: tuple[tuple[str, str, Role], ...] = (("admin@reliefnet.demo", "Asha Rao (Admin)", "admin"),
                 ("operator@reliefnet.demo", "Ravi Kumar (Operator)", "operator"),
                 ("viewer@reliefnet.demo", "Meera Shah (Viewer)", "viewer"))
DEFAULT_DEMO_PASSWORD = "ReliefNet-2026"  # noqa: S105 - shared demo login, mock mode only
# Shown on the sign-in page only in mock mode, where every record is simulated.
DEMO_PASSWORD_HINT = DEFAULT_DEMO_PASSWORD if not os.getenv("DEMO_PASSWORD") else "set by DEMO_PASSWORD"


def bootstrap_accounts(store: AccountStore, settings: Settings) -> None:
    """Seed demo accounts in mock mode, and the first admin from ADMIN_EMAIL / ADMIN_PASSWORD elsewhere."""
    if settings.mocks:
        password = os.getenv("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD
        for email, name, role in DEMO_ACCOUNTS:
            if store.get(email) is None:
                store.create(email, name, role, password)
    admin_email, admin_password = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
    if admin_email and admin_password and (store.count() == 0 or settings.mocks) and store.get(admin_email) is None:
        store.create(admin_email, "Administrator", "admin", admin_password)
