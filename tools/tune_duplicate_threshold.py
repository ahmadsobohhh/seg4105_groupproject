"""Measure duplicate-detection precision and recall at several similarity thresholds.

Run from the repository root:  python tools/tune_duplicate_threshold.py
Ground truth: two historical tickets are true duplicates when they describe the same component
and the same problem (the generator records both in the description's first sentence).
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.generate_sample_data import CATEGORIES  # noqa: E402
from triage.engine import TriageEngine  # noqa: E402

SAMPLE = 400


def problem_key(ticket):
    text = ticket["description"][4:].lower()  # skip "The "
    for spec in CATEGORIES.values():
        for subject in spec["subjects"]:
            if text.startswith(subject.lower() + " "):
                rest = text[len(subject) + 1:]
                for problem in spec["problems"]:
                    if rest.startswith(problem.lower()):
                        return subject, problem
    return None


def main():
    corpus = json.loads((ROOT / "sample_data" / "historical_tickets.json").read_text(encoding="utf-8"))
    engine = TriageEngine(corpus)
    sample = corpus[:SAMPLE]
    keys = [problem_key(t) for t in sample]
    vectors = [engine.tfidf.vector(f"{t['title']}. {t['title']}. {t['description']}") for t in sample]
    pairs = [(engine.tfidf.cosine(vectors[i], vectors[j]), keys[i] == keys[j])
             for i, j in itertools.combinations(range(len(sample)), 2)]
    positives = sum(is_dup for _, is_dup in pairs)
    print(f"{len(pairs)} pairs, {positives} true duplicates\n")
    print("threshold  precision  recall   F1     false flags")
    for threshold in (0.45, 0.50, 0.55, 0.58, 0.60, 0.62, 0.65, 0.70):
        tp = sum(1 for score, is_dup in pairs if score >= threshold and is_dup)
        fp = sum(1 for score, is_dup in pairs if score >= threshold and not is_dup)
        precision = tp / (tp + fp) if tp + fp else 0
        recall = tp / positives
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
        print(f"{threshold:9.2f}  {precision:9.1%}  {recall:6.1%}  {f1:5.3f}  {fp:11d}")


if __name__ == "__main__":
    main()
