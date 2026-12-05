"""Small, dependency-free machine-learning toolkit used by the triage engine.

* tokenize()          - normalises text into word and bigram features
* NaiveBayes          - multinomial Naive Bayes classifier with per-word explanations
* TfidfIndex          - TF-IDF vectors and cosine similarity for duplicate detection

Everything is pure Python so the platform runs anywhere Python 3.12+ runs, with no pip install.
"""

import math
import re
from collections import Counter, defaultdict

STOP_WORDS = frozenset("""
a an and are as at be been but by can for from has have i if in into is it its of on or our so
than that the their them then there these they this to too was we were when where which while
who will with after before also any all ever does did do just only same some very what
""".split())

_TOKEN = re.compile(r"[a-z][a-z0-9_]+|\d{3}")


def _stem(word):
    """A deliberately light stemmer: enough to merge 'crashes/crashed/crashing' -> 'crash'."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokenize(text, bigrams=True):
    words = [_stem(w) for w in _TOKEN.findall(text.lower()) if w not in STOP_WORDS]
    if bigrams:
        words += [f"{a}_{b}" for a, b in zip(words, words[1:])]
    return words


class NaiveBayes:
    """Multinomial Naive Bayes with Laplace smoothing.

    predict_proba() returns calibrated-enough probabilities for a confidence score, and
    explain() returns the words that pushed the decision towards the predicted label.
    """

    def __init__(self, alpha=1.0, temperature=None):
        self.alpha = alpha
        self.temperature = temperature  # None -> scale with document length (see predict_proba)
        self.labels = []

    def fit(self, documents, labels):
        self.word_counts = defaultdict(Counter)
        self.label_counts = Counter(labels)
        for doc, label in zip(documents, labels):
            self.word_counts[label].update(tokenize(doc))
        self.labels = sorted(self.label_counts)
        self.vocabulary = set().union(*self.word_counts.values()) if self.word_counts else set()
        self.totals = {label: sum(self.word_counts[label].values()) for label in self.labels}
        total_docs = sum(self.label_counts.values())
        self.priors = {label: math.log(self.label_counts[label] / total_docs) for label in self.labels}
        return self

    def _log_likelihood(self, word, label):
        count = self.word_counts[label][word]
        return math.log((count + self.alpha) / (self.totals[label] + self.alpha * len(self.vocabulary)))

    def predict_proba(self, document):
        tokens = [t for t in tokenize(document) if t in self.vocabulary]
        scores = {
            label: self.priors[label] + sum(self._log_likelihood(t, label) for t in tokens)
            for label in self.labels
        }
        # Naive Bayes multiplies many "independent" word probabilities, so raw posteriors are
        # almost always 0 or 1. Dividing the log scores by a temperature that grows with the
        # number of words gives confidence values a reviewer can actually use.
        temperature = self.temperature or max(1.0, math.sqrt(len(tokens)))
        top = max(scores.values())
        exp = {label: math.exp((score - top) / temperature) for label, score in scores.items()}
        norm = sum(exp.values())
        # Few recognised words means little evidence: shrink towards a uniform guess so that a
        # vague report ("something is off") does not come back with a high confidence.
        known, prior_weight, uniform = len(tokens), 3.0, 1 / len(self.labels)
        exp = {label: (known * value / norm + prior_weight * uniform) / (known + prior_weight)
               for label, value in exp.items()}
        norm = 1.0
        return dict(sorted(((label, value / norm) for label, value in exp.items()), key=lambda kv: -kv[1]))

    def predict(self, document):
        return next(iter(self.predict_proba(document)))

    def explain(self, document, label, limit=5):
        """Words with the largest positive evidence for `label` compared with the other labels."""
        others = [other for other in self.labels if other != label]
        evidence = {}
        for token in set(tokenize(document)):
            if token not in self.vocabulary or not others:
                continue
            mine = self._log_likelihood(token, label)
            rest = max(self._log_likelihood(token, other) for other in others)
            if mine - rest > 0.4:
                evidence[token] = mine - rest
        ranked = sorted(evidence.items(), key=lambda kv: -kv[1])[:limit]
        return [token.replace("_", " ") for token, _ in ranked]


class TfidfIndex:
    """TF-IDF weighting fitted on a corpus; vectors are L2-normalised so cosine = dot product.

    Unigrams by default: duplicate reports are usually paraphrases ("keeps crashing" vs "crashes
    under load"), and bigrams penalise rewording much more than they help.
    """

    def __init__(self, bigrams=False):
        self.bigrams = bigrams

    def fit(self, documents):
        doc_freq = Counter()
        for doc in documents:
            doc_freq.update(set(tokenize(doc, self.bigrams)))
        n = max(len(documents), 1)
        self.idf = {term: math.log((1 + n) / (1 + df)) + 1 for term, df in doc_freq.items()}
        self.default_idf = math.log(1 + n) + 1
        return self

    def vector(self, document):
        counts = Counter(tokenize(document, self.bigrams))
        weights = {term: (1 + math.log(tf)) * self.idf.get(term, self.default_idf) for term, tf in counts.items()}
        norm = math.sqrt(sum(w * w for w in weights.values())) or 1.0
        return {term: w / norm for term, w in weights.items()}

    @staticmethod
    def cosine(left, right):
        if len(left) > len(right):
            left, right = right, left
        return sum(weight * right.get(term, 0.0) for term, weight in left.items())
