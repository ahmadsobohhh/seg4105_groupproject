"""SQLite persistence: tickets, AI recommendations, human decisions, feedback, users and audit log."""

import json
import sqlite3
import time
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('reporter', 'triager', 'manager')),
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL DEFAULT 'web',
    external_ref TEXT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    logs TEXT NOT NULL DEFAULT '',
    reporter TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'corrected', 'duplicate')),
    ai TEXT NOT NULL,
    final_category TEXT,
    final_severity TEXT,
    final_team TEXT,
    duplicate_of INTEGER REFERENCES tickets(id),
    reviewer TEXT,
    review_note TEXT,
    reviewed_at REAL,
    UNIQUE (source, external_ref)
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    field TEXT NOT NULL,
    ai_value TEXT,
    human_value TEXT,
    reviewer TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS routing_rules (
    category TEXT PRIMARY KEY,
    team TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_runs (
    id INTEGER PRIMARY KEY,
    created_at REAL NOT NULL,
    trained_by TEXT NOT NULL,
    corpus_size INTEGER NOT NULL,
    metrics TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    at REAL NOT NULL,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    ticket_id INTEGER
);
"""


class Store:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return _Tx(db)

    # ---- users and sessions --------------------------------------------------------------------
    def add_user(self, username, display_name, role, password_hash, salt):
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO users (username, display_name, role, password_hash, salt) "
                       "VALUES (?, ?, ?, ?, ?)", (username, display_name, role, password_hash, salt))

    def user_by_name(self, username):
        with self.connect() as db:
            return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

    def create_session(self, token_hash, user_id, ttl):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash, user_id, time.time() + ttl))

    def session_user(self, token_hash):
        with self.connect() as db:
            return db.execute("SELECT u.id, u.username, u.display_name, u.role FROM sessions s "
                              "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                              (token_hash, time.time())).fetchone()

    def delete_session(self, token_hash):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    # ---- routing rules -------------------------------------------------------------------------
    def routing(self, defaults):
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM routing_rules LIMIT 1").fetchone():
                db.executemany("INSERT INTO routing_rules VALUES (?, ?)", defaults.items())
            return dict(db.execute("SELECT category, team FROM routing_rules ORDER BY category").fetchall())

    def set_routing(self, rules):
        with self.connect() as db:
            db.executemany("UPDATE routing_rules SET team = ? WHERE category = ?",
                           [(team, category) for category, team in rules.items()])

    # ---- tickets -------------------------------------------------------------------------------
    def comparison_set(self, limit=500):
        """Recent tickets that new reports are compared against for duplicates."""
        with self.connect() as db:
            rows = db.execute("SELECT id, title, description, status FROM tickets "
                              "WHERE status != 'duplicate' ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    def exists(self, source, external_ref):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM tickets WHERE source = ? AND external_ref = ?",
                              (source, external_ref)).fetchone() is not None

    def insert_ticket(self, ticket, ai):
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO tickets (source, external_ref, title, description, logs, reporter, created_at, ai) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ticket.get("source", "web"), ticket.get("external_ref"), ticket["title"], ticket["description"],
                 ticket.get("logs", ""), ticket["reporter"], ticket.get("created_at", time.time()), json.dumps(ai)))
            return cursor.lastrowid

    def ticket(self, ticket_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        return _ticket(row) if row else None

    def tickets(self, status=None, reporter=None, limit=200):
        query, args = "SELECT * FROM tickets WHERE 1=1", []
        if status:
            query += " AND status = ?"
            args.append(status)
        if reporter:
            query += " AND reporter = ?"
            args.append(reporter)
        query += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.connect() as db:
            return [_ticket(row) for row in db.execute(query, args).fetchall()]

    def review(self, ticket_id, status, category, severity, team, duplicate_of, reviewer, note, feedback):
        now = time.time()
        with self.connect() as db:
            db.execute("UPDATE tickets SET status = ?, final_category = ?, final_severity = ?, final_team = ?, "
                       "duplicate_of = ?, reviewer = ?, review_note = ?, reviewed_at = ? WHERE id = ?",
                       (status, category, severity, team, duplicate_of, reviewer, note, now, ticket_id))
            db.executemany("INSERT INTO feedback (ticket_id, field, ai_value, human_value, reviewer, created_at) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           [(ticket_id, field, old, new, reviewer, now) for field, old, new in feedback])

    def reviewed_examples(self):
        """Human-confirmed labels, fed back into training (the learning loop)."""
        with self.connect() as db:
            rows = db.execute("SELECT title, description, final_category, final_severity, final_team FROM tickets "
                              "WHERE status IN ('approved', 'corrected') AND final_category IS NOT NULL").fetchall()
        return [{"title": r["title"], "description": r["description"], "category": r["final_category"],
                 "severity": r["final_severity"], "team": r["final_team"]} for r in rows]

    def feedback(self, limit=50):
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT f.*, t.title FROM feedback f JOIN tickets t ON t.id = f.ticket_id "
                "ORDER BY f.id DESC LIMIT ?", (limit,)).fetchall()]

    # ---- model runs, audit, metrics ------------------------------------------------------------
    def add_model_run(self, trained_by, corpus_size, metrics):
        with self.connect() as db:
            db.execute("INSERT INTO model_runs (created_at, trained_by, corpus_size, metrics) VALUES (?, ?, ?, ?)",
                       (time.time(), trained_by, corpus_size, json.dumps(metrics)))

    def model_runs(self, limit=10):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM model_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{**dict(r), "metrics": json.loads(r["metrics"])} for r in rows]

    def audit(self, username, action, ticket_id=None):
        with self.connect() as db:
            db.execute("INSERT INTO audit_log (at, username, action, ticket_id) VALUES (?, ?, ?, ?)",
                       (time.time(), username, action, ticket_id))

    def audit_entries(self, limit=30):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]

    def raw_review_rows(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT status, ai, final_category, final_severity, final_team, created_at, reviewed_at, source "
                "FROM tickets").fetchall()]


class _Tx:
    """Context manager: commit on success, roll back on error, always close."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, exc_type, *_):
        with closing(self.db):
            if exc_type is None:
                self.db.commit()
            else:
                self.db.rollback()


def _ticket(row):
    item = dict(row)
    item["ai"] = json.loads(item["ai"])
    return item
