"""Application service: the workflows from the context data-flow diagram.

Bug reporter        -> submit()          -> triage findings and status
Existing ticket sys -> import_from()     -> tickets triaged on arrival
Triage engineer     -> review()          -> approve / correct / mark duplicate (human in control)
Project manager     -> metrics(), retrain(), set_routing()
"""

import json
import statistics
import threading
from pathlib import Path

from . import connectors, llm
from .engine import DEFAULT_ROUTING, SEVERITIES, TriageEngine, evaluate
from .store import Store

CORPUS = Path(__file__).resolve().parents[1] / "sample_data" / "historical_tickets.json"
STATUSES = {"approve": "approved", "correct": "corrected", "duplicate": "duplicate"}


class ValidationError(ValueError):
    pass


class TriageService:
    def __init__(self, database_path, corpus_path=CORPUS):
        self.store = Store(Path(database_path))
        self.historical = json.loads(Path(corpus_path).read_text(encoding="utf-8"))
        self.lock = threading.Lock()
        self.engine = TriageEngine(self.historical + self.store.reviewed_examples(),
                                   self.store.routing(DEFAULT_ROUTING))
        if not self.store.model_runs(1):
            self.store.add_model_run("system", len(self.historical), evaluate(self.historical, self.engine.routing))

    # ---- intake ------------------------------------------------------------------------------
    def submit(self, user, title, description, logs=""):
        title, description, logs = (_clean(title, 160, "title"), _clean(description, 4000, "description"),
                                    _clean(logs, 20000, "logs", required=False))
        ticket = {"title": title, "description": description, "logs": logs, "reporter": user["username"]}
        ticket_id = self._triage_and_store(ticket)
        self.store.audit(user["username"], "submitted report", ticket_id)
        return self.store.ticket(ticket_id)

    def import_from(self, user, source):
        if source not in connectors.CONNECTORS:
            raise ValidationError("Unknown source.")
        items, mode = connectors.CONNECTORS[source]()
        created = []
        for item in items:
            if not item["title"] or self.store.exists(item["source"], item["external_ref"]):
                continue
            created.append(self._triage_and_store(item))
        self.store.audit(user["username"], f"imported {len(created)} tickets from {source} ({mode})")
        return {"source": source, "mode": mode, "fetched": len(items), "created": len(created), "ids": created}

    def _triage_and_store(self, ticket):
        with self.lock:
            existing = self.store.comparison_set()
            ai = self.engine.triage(ticket["title"], ticket["description"], ticket.get("logs", ""), existing)
            llm_summary = llm.summarize(ticket["title"], ticket["description"], ai["log_analysis"])
            if llm_summary:
                ai["summary_extractive"], ai["summary"], ai["summary_source"] = ai["summary"], llm_summary, "llm"
            else:
                ai["summary_source"] = "extractive"
            return self.store.insert_ticket(ticket, ai)

    # ---- human review ------------------------------------------------------------------------
    def review(self, user, ticket_id, action, category=None, severity=None, team=None, duplicate_of=None, note=""):
        ticket = self.store.ticket(ticket_id)
        if not ticket:
            raise LookupError("Ticket not found.")
        if action not in STATUSES:
            raise ValidationError("Action must be approve, correct or duplicate.")
        ai = ticket["ai"]
        if action == "approve":
            category, severity, team = ai["category"], ai["severity"], ai["team"]
        elif action == "correct":
            if category not in self.engine.routing or severity not in SEVERITIES or not (team or "").strip():
                raise ValidationError("Choose a valid category, severity and team.")
            team = team.strip()[:60]
        if action == "duplicate":
            original = self.store.ticket(int(duplicate_of or 0))
            if not original or original["id"] == ticket_id:
                raise ValidationError("Choose the original ticket this one duplicates.")
            duplicate_of, category, severity, team = original["id"], None, None, None
        else:
            duplicate_of = None
        feedback = []
        if action == "correct":
            feedback = [(field, ai[field], value) for field, value in
                        (("category", category), ("severity", severity), ("team", team)) if ai[field] != value]
            if not feedback:
                action = "approve"
        suggested = (ai.get("possible_duplicate") or {}).get("id")
        if action == "duplicate" and suggested != duplicate_of:
            feedback.append(("duplicate", str(suggested), str(duplicate_of)))
        if action != "duplicate" and suggested:
            feedback.append(("duplicate", str(suggested), "not a duplicate"))
        self.store.review(ticket_id, STATUSES[action], category, severity, team, duplicate_of,
                          user["username"], _clean(note, 500, "note", required=False), feedback)
        self.store.audit(user["username"], f"{STATUSES[action]} ticket", ticket_id)
        return self.store.ticket(ticket_id)

    # ---- model management ----------------------------------------------------------------------
    def retrain(self, user):
        reviewed = self.store.reviewed_examples()
        corpus = self.historical + reviewed
        with self.lock:
            self.engine = TriageEngine(corpus, self.store.routing(DEFAULT_ROUTING))
        metrics = evaluate(corpus, self.engine.routing)
        metrics["human_reviewed_examples"] = len(reviewed)
        self.store.add_model_run(user["username"], len(corpus), metrics)
        self.store.audit(user["username"], f"retrained models on {len(corpus)} tickets")
        return {"corpus_size": len(corpus), "human_reviewed_examples": len(reviewed), "metrics": metrics}

    def set_routing(self, user, rules):
        current = self.store.routing(DEFAULT_ROUTING)
        cleaned = {}
        for category, team in rules.items():
            if category not in current or not isinstance(team, str) or not team.strip():
                raise ValidationError("Every routing rule needs a known category and a team name.")
            cleaned[category] = team.strip()[:60]
        self.store.set_routing(cleaned)
        with self.lock:
            self.engine.routing = self.store.routing(DEFAULT_ROUTING)
        self.store.audit(user["username"], "updated routing rules")
        return self.engine.routing

    def preview(self, title, description, logs=""):
        """Triage without saving, used by the live 'what would the AI say?' panel."""
        return self.engine.triage(_clean(title, 160, "title"), _clean(description, 4000, "description"),
                                  _clean(logs, 20000, "logs", required=False), self.store.comparison_set())

    # ---- reporting ---------------------------------------------------------------------------
    def metrics(self):
        rows = self.store.raw_review_rows()
        reviewed = [r for r in rows if r["status"] in ("approved", "corrected")]
        agree = {field: 0 for field in ("category", "severity", "team")}
        for row in reviewed:
            ai = json.loads(row["ai"])
            for field in agree:
                agree[field] += ai[field] == row[f"final_{field}"]
        flagged = [r for r in rows if json.loads(r["ai"]).get("possible_duplicate")]
        confirmed = sum(1 for r in flagged if r["status"] == "duplicate")
        durations = [r["reviewed_at"] - r["created_at"] for r in rows
                     if r["reviewed_at"] and r["source"] == "web"]
        open_rows = [json.loads(r["ai"]) for r in rows if r["status"] == "pending"]
        n = len(reviewed)
        return {
            "total": len(rows),
            "pending": len(open_rows),
            "reviewed": n,
            "duplicates_confirmed": sum(1 for r in rows if r["status"] == "duplicate"),
            "duplicates_flagged": len(flagged),
            "duplicate_precision": round(confirmed / len(flagged), 3) if flagged else None,
            "agreement": {field: (round(hits / n, 3) if n else None) for field, hits in agree.items()},
            "median_review_seconds": round(statistics.median(durations)) if durations else None,
            "open_by_severity": {s: sum(1 for ai in open_rows if ai["severity"] == s) for s in reversed(SEVERITIES)},
            "open_by_team": _count(ai["team"] for ai in open_rows),
            "by_source": _count(r["source"] for r in rows),
            "model": self.store.model_runs(1)[0],
        }

    def model_info(self):
        return {
            "training_size": self.engine.training_size,
            "categories": sorted(self.engine.routing),
            "severities": SEVERITIES,
            "routing": self.engine.routing,
            "runs": self.store.model_runs(),
            "feedback": self.store.feedback(),
            "llm_enabled": bool(llm.os.environ.get("ANTHROPIC_API_KEY")),
        }


def _clean(value, limit, name, required=True):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValidationError(f"The {name} must be text.")
    value = value.strip()
    if required and not value:
        raise ValidationError(f"Enter a {name}.")
    if len(value) > limit:
        raise ValidationError(f"The {name} must be at most {limit} characters.")
    return value


def _count(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))
