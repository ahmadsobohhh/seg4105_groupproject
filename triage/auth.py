"""Authentication and role-based access control (project risk 2: data privacy and security).

* Passwords are stored as salted PBKDF2-SHA256 hashes, never in clear text.
* Session tokens are random 256-bit values; only their SHA-256 hash is stored in the database.
* Cookies are HttpOnly + SameSite=Strict, which also blocks cross-site request forgery.
* Repeated failed logins for a username are throttled.
"""

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

SESSION_TTL = 8 * 60 * 60
ITERATIONS = 200_000
ROLES = {
    "reporter": {"submit", "view_own"},
    "triager": {"submit", "view_own", "view_all", "review", "import"},
    "manager": {"submit", "view_own", "view_all", "review", "import", "metrics", "retrain", "routing"},
}
DEMO_USERS = [
    ("reporter", "Dana Reporter", "reporter"),
    ("triager", "Sam Triage", "triager"),
    ("manager", "Morgan Manager", "manager"),
]


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return digest, salt


def verify_password(password, digest, salt):
    return hmac.compare_digest(hash_password(password, salt)[0], digest)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def seed_demo_users(store):
    """Demo accounts for the class demonstration. Override the password with TRIAGE_DEMO_PASSWORD."""
    password = os.environ.get("TRIAGE_DEMO_PASSWORD", "demo1234")
    for username, display_name, role in DEMO_USERS:
        if not store.user_by_name(username):
            store.add_user(username, display_name, role, *hash_password(password))


def can(user, permission):
    return user is not None and permission in ROLES.get(user["role"], set())


class LoginThrottle:
    def __init__(self, limit=5, window=60):
        self.limit, self.window = limit, window
        self.failures = defaultdict(deque)

    def blocked(self, username):
        attempts = self.failures[username]
        while attempts and attempts[0] < time.time() - self.window:
            attempts.popleft()
        return len(attempts) >= self.limit

    def fail(self, username):
        self.failures[username].append(time.time())

    def reset(self, username):
        self.failures.pop(username, None)
