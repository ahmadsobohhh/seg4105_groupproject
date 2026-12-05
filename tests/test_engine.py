import json
import unittest
from pathlib import Path

from triage.engine import TriageEngine, analyze_logs, evaluate, split_logs
from triage.ml import NaiveBayes, TfidfIndex, tokenize

CORPUS = json.loads((Path(__file__).resolve().parents[1] / "sample_data" / "historical_tickets.json").read_text())


class MLTests(unittest.TestCase):
    def test_tokenize_stems_and_drops_stop_words(self):
        self.assertEqual(tokenize("The service crashes", bigrams=False), ["service", "crash"])
        self.assertIn("service_crash", tokenize("The service crashes"))

    def test_naive_bayes_learns_and_explains(self):
        model = NaiveBayes().fit(["login password fails", "button layout broken", "password reset login"],
                                 ["Auth", "UI", "Auth"])
        self.assertEqual(model.predict("password problem"), "Auth")
        self.assertIn("password", model.explain("password problem", "Auth"))
        self.assertAlmostEqual(sum(model.predict_proba("anything at all").values()), 1.0)

    def test_tfidf_cosine(self):
        index = TfidfIndex().fit(["a login bug", "a layout bug", "export fails"])
        same = index.vector("login bug")
        self.assertAlmostEqual(index.cosine(same, same), 1.0)
        self.assertLess(index.cosine(same, index.vector("export fails")), 0.1)


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = TriageEngine(CORPUS)

    def test_classifies_routes_and_explains(self):
        result = self.engine.triage("Users cannot sign in with SSO",
                                    "Since the identity provider change, single sign-on redirects in a loop.")
        self.assertEqual(result["category"], "Authentication")
        self.assertEqual(result["team"], "Identity")
        self.assertTrue(result["category_evidence"])

    def test_critical_signal_raises_severity(self):
        result = self.engine.triage("Search page broken", "Production is down for all customers.")
        self.assertEqual(result["severity"], "Critical")

    def test_security_floor(self):
        result = self.engine.triage("Profile page XSS", "The bio field allows script injection. Only one user noticed.")
        self.assertIn(result["severity"], ("High", "Critical"))
        self.assertIn("security-sensitive", result["attention"])

    def test_vague_report_has_low_confidence(self):
        result = self.engine.triage("Weird thing", "Something is off sometimes.")
        self.assertLess(result["category_confidence"], 0.6)
        self.assertIn("low classification confidence", result["attention"])

    def test_detects_reworded_duplicate_and_ignores_unrelated(self):
        existing = [{"id": 7, "title": "Checkout service crashes under load during peak traffic",
                     "description": "The checkout service crashes under load during peak traffic.\n{noformat}\n"
                                    "2026-11-28 14:02:12 ERROR PaymentClient - SocketTimeoutException\n{noformat}",
                     "status": "pending"}]
        dup = self.engine.triage("Checkout service keeps crashing at peak traffic",
                                 "The checkout service crashes under heavy load in the evening.", existing=existing)
        self.assertEqual(dup["possible_duplicate"]["id"], 7)
        other = self.engine.triage("Invoice total is wrong", "Tax rate applied twice on Quebec invoices.", existing=existing)
        self.assertIsNone(other["possible_duplicate"])

    def test_log_analysis(self):
        info = analyze_logs("2026-01-01 10:00:00 ERROR Api - java.net.SocketTimeoutException: timed out\n"
                            "2026-01-01 10:00:05 FATAL JVM - java.lang.OutOfMemoryError: heap\n"
                            "2026-01-01 10:00:06 ERROR Gateway - Request failed: HTTP 503\n")
        self.assertEqual(info["error_count"], 3)
        self.assertEqual(info["exceptions"][:2], ["SocketTimeoutException", "OutOfMemoryError"])
        self.assertEqual(info["http_5xx"], ["503"])
        self.assertEqual(info["first_seen"], "2026-01-01 10:00:00")

    def test_logs_in_description_are_separated_and_summarised(self):
        prose, logs = split_logs("Payments fail.\n```\n2026-01-01 10:00:00 FATAL Pay - OutOfMemoryError\n```")
        self.assertEqual(prose, "Payments fail.")
        self.assertIn("OutOfMemoryError", logs)
        result = self.engine.triage("Payments fail", "Payments fail.\n```\n2026-01-01 10:00:00 FATAL Pay - OutOfMemoryError\n```")
        self.assertIn("OutOfMemoryError", result["summary"])
        self.assertIn(result["severity"], ("High", "Critical"))

    def test_meets_accuracy_target_and_beats_keyword_baseline(self):
        metrics = evaluate(CORPUS)
        self.assertGreaterEqual(metrics["category_accuracy"], 0.90)
        self.assertGreaterEqual(metrics["severity_accuracy"], 0.90)
        self.assertGreaterEqual(metrics["routing_accuracy"], 0.90)
        self.assertGreater(metrics["category_accuracy"], metrics["baseline_category_accuracy"] + 0.5)


if __name__ == "__main__":
    unittest.main()
