import io
import json
import os
import unittest
from unittest import mock

from triage import auth, connectors, llm


class ConnectorTests(unittest.TestCase):
    def test_parse_jira_including_cloud_document_format(self):
        payload = {"issues": [
            {"key": "A-1", "fields": {"summary": "Crash", "description": "Plain text", "reporter": {"displayName": "Q"}}},
            {"key": "A-2", "fields": {"summary": "Bug", "description": {"type": "doc", "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "Rich text body"}]}]}}},
        ]}
        tickets = connectors.parse_jira(payload)
        self.assertEqual([t["external_ref"] for t in tickets], ["A-1", "A-2"])
        self.assertEqual(tickets[1]["description"], "Rich text body")

    def test_parse_github_skips_pull_requests(self):
        tickets = connectors.parse_github([
            {"number": 1, "title": "Bug", "body": None, "user": {"login": "x"}},
            {"number": 2, "title": "PR", "body": "", "pull_request": {}},
        ])
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0]["description"], "(no description)")

    def test_sample_mode_without_credentials(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            tickets, mode = connectors.fetch_jira()
        self.assertEqual(mode, "sample")
        self.assertTrue(tickets)


class LlmTests(unittest.TestCase):
    def test_disabled_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(llm.summarize("t", "d", None))

    def test_uses_response_and_falls_back_on_error(self):
        def ok(request, timeout):
            body = json.dumps({"content": [{"type": "text", "text": "Short summary."}]}).encode()
            return mock.MagicMock(__enter__=lambda s: io.BytesIO(body), __exit__=lambda *a: False)

        def broken(request, timeout):
            raise OSError("offline")

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}):
            self.assertEqual(llm.summarize("t", "d", None, opener=ok), "Short summary.")
            self.assertIsNone(llm.summarize("t", "d", None, opener=broken))


class AuthTests(unittest.TestCase):
    def test_password_hashing(self):
        digest, salt = auth.hash_password("secret")
        self.assertTrue(auth.verify_password("secret", digest, salt))
        self.assertFalse(auth.verify_password("Secret", digest, salt))
        self.assertNotIn("secret", digest)

    def test_role_permissions(self):
        self.assertTrue(auth.can({"role": "manager"}, "retrain"))
        self.assertFalse(auth.can({"role": "triager"}, "retrain"))
        self.assertFalse(auth.can({"role": "reporter"}, "view_all"))
        self.assertFalse(auth.can(None, "submit"))


if __name__ == "__main__":
    unittest.main()
