"""End-to-end tests through the real HTTP server, using a throwaway database."""

import http.cookiejar
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ["TRIAGE_QUIET"] = "1"
import app  # noqa: E402


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, content_type="application/json"):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": content_type} if data else {})
        try:
            with self.opener.open(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def login(self, username):
        return self.call("POST", "/api/login", {"username": username, "password": "demo1234"})


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server, cls.service = app.create_server(port=0, database=Path(cls.tmp.name) / "test.sqlite3")
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def client(self, role=None):
        client = Client(self.base)
        if role:
            self.assertEqual(client.login(role)[0], 200)
        return client

    def test_health_and_page(self):
        with urllib.request.urlopen(self.base + "/health") as response:
            self.assertEqual(json.loads(response.read())["status"], "ok")
        with urllib.request.urlopen(self.base + "/") as response:
            self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_authentication_required_and_bad_password_rejected(self):
        anonymous = self.client()
        self.assertEqual(anonymous.call("GET", "/api/tickets")[0], 401)
        self.assertEqual(anonymous.call("POST", "/api/login", {"username": "manager", "password": "nope"})[0], 401)

    def test_login_throttle(self):
        client = self.client()
        for _ in range(5):
            client.call("POST", "/api/login", {"username": "ghost", "password": "x"})
        self.assertEqual(client.call("POST", "/api/login", {"username": "ghost", "password": "x"})[0], 429)

    def test_full_triage_workflow(self):
        reporter, triager, manager = self.client("reporter"), self.client("triager"), self.client("manager")

        status, ticket = reporter.call("POST", "/api/tickets", {
            "title": "Login session expires immediately", "description": "Users are signed out right after login. No workaround."})
        self.assertEqual(status, 201)
        self.assertEqual(ticket["ai"]["category"], "Authentication")
        self.assertEqual(ticket["status"], "pending")

        # Reporters only see their own tickets and cannot review or see metrics.
        self.assertEqual(reporter.call("POST", f"/api/tickets/{ticket['id']}/review", {"action": "approve"})[0], 403)
        self.assertEqual(reporter.call("GET", "/api/metrics")[0], 403)

        # Same report again: flagged as a duplicate of the first.
        _, second = reporter.call("POST", "/api/tickets", {
            "title": "Login session expires immediately", "description": "Users are signed out right after login."})
        self.assertEqual(second["ai"]["possible_duplicate"]["id"], ticket["id"])

        # Triager corrects the first ticket and closes the second as a duplicate.
        new_severity = "Low" if ticket["ai"]["severity"] != "Low" else "Critical"
        status, reviewed = triager.call("POST", f"/api/tickets/{ticket['id']}/review",
                                        {"action": "correct", "category": "Authentication", "severity": new_severity, "team": "Identity"})
        self.assertEqual((status, reviewed["status"], reviewed["final_severity"]), (200, "corrected", new_severity))
        status, dup = triager.call("POST", f"/api/tickets/{second['id']}/review", {"action": "duplicate", "duplicate_of": ticket["id"]})
        self.assertEqual((status, dup["status"], dup["duplicate_of"]), (200, "duplicate", ticket["id"]))

        # The Jira update payload reflects the human decision.
        _, payload = triager.call("GET", f"/api/tickets/{ticket['id']}/jira-payload")
        self.assertEqual(payload["fields"]["priority"]["name"], {"Low": "Low", "Critical": "Highest"}[new_severity])

        # Manager sees metrics, the correction as feedback, and can retrain with it.
        _, metrics = manager.call("GET", "/api/metrics")
        self.assertGreaterEqual(metrics["duplicates_confirmed"], 1)
        _, info = manager.call("GET", "/api/model")
        self.assertTrue(any(f["field"] == "severity" and f["human_value"] == new_severity for f in info["feedback"]))
        status, run = manager.call("POST", "/api/model/retrain", {})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(run["human_reviewed_examples"], 1)
        self.assertEqual(triager.call("POST", "/api/model/retrain", {})[0], 403)

    def test_import_is_idempotent_and_skips_pull_requests(self):
        triager = self.client("triager")
        _, first = triager.call("POST", "/api/import", {"source": "github"})
        _, again = triager.call("POST", "/api/import", {"source": "github"})
        self.assertEqual(first["fetched"], 8)  # 9 items in the export, one is a pull request
        self.assertEqual(again["created"], 0)
        _, jira = triager.call("POST", "/api/import", {"source": "jira"})
        log_ticket = self.service.store.ticket(jira["ids"][0]) if jira["ids"] else None
        if log_ticket:
            self.assertTrue(log_ticket["ai"]["log_analysis"]["exceptions"])

    def test_routing_rules_update(self):
        manager = self.client("manager")
        status, rules = manager.call("PUT", "/api/routing", {"rules": {"Payments & Billing": "Revenue Engineering"}})
        self.assertEqual((status, rules["Payments & Billing"]), (200, "Revenue Engineering"))
        _, ticket = manager.call("POST", "/api/tickets", {"title": "Customers charged twice",
                                                          "description": "Credit card charged twice for annual plans."})
        self.assertEqual(ticket["ai"]["team"], "Revenue Engineering")
        manager.call("PUT", "/api/routing", {"rules": {"Payments & Billing": "Billing"}})

    def test_input_validation(self):
        client = self.client("reporter")
        self.assertEqual(client.call("POST", "/api/tickets", {"title": "", "description": "x"})[0], 400)
        self.assertEqual(client.call("POST", "/api/tickets", {"title": "x" * 161, "description": "x"})[0], 400)
        self.assertEqual(client.call("POST", "/api/tickets", ["not", "an", "object"])[0], 400)
        self.assertEqual(client.call("POST", "/api/tickets", {"title": "a", "description": "b"}, content_type="text/plain")[0], 415)


if __name__ == "__main__":
    unittest.main()
