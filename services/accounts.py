"""User accounts with scrypt password hashes, roles and brute-force lockout."""

import hashlib
import hmac
import secrets
import sqlite3
from threading import Lock
from time import time

from core.models import ROLES, Role, UserView

SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 300
MIN_PASSWORD_LENGTH = 10
SALT_BYTES = 16


def hash_password(password: str, salt: bytes) -> bytes:
    """Derive a password hash with scrypt, a memory-hard key derivation function."""
    return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)


def password_problem(password: str) -> str | None:
    """Return why a password is too weak, or None if it is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if password.isalpha() or password.isdigit():
        return "Mix letters with numbers or symbols."
    return None


class AccountStore:
    """SQLite-backed accounts. One shared connection guarded by a lock keeps ':memory:' usable."""

    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = Lock()
        with self.lock, self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS users (
                email TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
                salt BLOB NOT NULL, hash BLOB NOT NULL, created_at INTEGER NOT NULL,
                failed INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0)""")
        self._dummy_salt = secrets.token_bytes(SALT_BYTES)

    def count(self) -> int:
        """Return how many accounts exist."""
        with self.lock:
            total: int = self.db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        return total

    def create(self, email: str, name: str, role: Role, password: str) -> UserView:
        """Create an account; raises ValueError for duplicates or weak passwords."""
        if role not in ROLES:
            raise ValueError("Unknown role.")
        problem = password_problem(password)
        if problem:
            raise ValueError(problem)
        salt = secrets.token_bytes(SALT_BYTES)
        digest = hash_password(password, salt)
        try:
            with self.lock, self.db:
                self.db.execute(
                    "INSERT INTO users (email, name, role, salt, hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (email.casefold(), name, role, salt, digest, int(time())),
                )
        except sqlite3.IntegrityError:
            raise ValueError("An account with this email already exists.") from None
        return UserView(email=email.casefold(), name=name, role=role)

    def get(self, email: str) -> UserView | None:
        """Read one account without its secrets."""
        with self.lock:
            row = self.db.execute("SELECT email, name, role FROM users WHERE email=?", (email.casefold(),)).fetchone()
        return UserView(email=row[0], name=row[1], role=row[2]) if row else None

    def list(self) -> list[UserView]:
        """List every account without secrets."""
        with self.lock:
            rows = self.db.execute("SELECT email, name, role FROM users ORDER BY created_at").fetchall()
        return [UserView(email=email, name=name, role=role) for email, name, role in rows]

    def set_role(self, email: str, role: Role) -> UserView:
        """Change an account's role."""
        if role not in ROLES:
            raise ValueError("Unknown role.")
        with self.lock, self.db:
            changed = self.db.execute("UPDATE users SET role=? WHERE email=?", (role, email.casefold())).rowcount
        if not changed:
            raise KeyError(email)
        user = self.get(email)
        if user is None:
            raise KeyError(email)
        return user

    def delete(self, email: str) -> None:
        """Remove an account."""
        with self.lock, self.db:
            if not self.db.execute("DELETE FROM users WHERE email=?", (email.casefold(),)).rowcount:
                raise KeyError(email)

    def verify(self, email: str, password: str) -> UserView:
        """Check credentials; raises PermissionError on failure or lockout without revealing which."""
        now = int(time())
        with self.lock:
            row = self.db.execute(
                "SELECT email, name, role, salt, hash, failed, locked_until FROM users WHERE email=?",
                (email.casefold(),),
            ).fetchone()
        if row is None:
            hash_password(password, self._dummy_salt)  # Same work as a real check, so timing does not leak accounts.
            raise PermissionError("Email or password is incorrect.")
        stored_email, name, role, salt, digest, failed, locked_until = row
        if locked_until > now:
            raise PermissionError("Too many failed attempts. Try again in a few minutes.")
        if not hmac.compare_digest(hash_password(password, salt), digest):
            failed += 1
            lock = now + LOCKOUT_SECONDS if failed >= MAX_FAILED_LOGINS else 0
            with self.lock, self.db:
                self.db.execute(
                    "UPDATE users SET failed=?, locked_until=? WHERE email=?",
                    (0 if lock else failed, lock, stored_email),
                )
            raise PermissionError("Email or password is incorrect.")
        if failed:
            with self.lock, self.db:
                self.db.execute("UPDATE users SET failed=0 WHERE email=?", (stored_email,))
        return UserView(email=stored_email, name=name, role=role)
