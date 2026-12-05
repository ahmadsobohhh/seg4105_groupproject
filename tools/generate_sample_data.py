"""Generate the synthetic, labelled bug-report corpus used to train and evaluate the models.

Run from the repository root:  python tools/generate_sample_data.py
The output is deterministic (fixed seed), so the committed JSON files can be regenerated exactly.
No real customer data is used anywhere in this project.
"""

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "sample_data"
SEED = 4105
LABEL_NOISE = 0.04  # a few mislabelled tickets, as in any real historical backlog

CATEGORIES = {
    "Authentication": {
        "subjects": ["login page", "single sign-on", "password reset", "session token", "two-factor prompt",
                     "OAuth callback", "account lockout", "remember-me cookie", "SAML assertion", "sign-in form"],
        "problems": ["rejects valid credentials", "redirects in a loop", "expires immediately", "never sends the code",
                     "returns 401 Unauthorized", "logs users out randomly", "fails with invalid_grant",
                     "accepts an expired token", "shows a blank screen after sign-in", "locks the account after one attempt"],
        "context": ["after the identity provider update", "for users with SSO enabled", "on the mobile app",
                    "when the session is refreshed", "for newly invited users", "since the auth service deploy"],
    },
    "User Interface": {
        "subjects": ["dashboard layout", "settings page", "dropdown menu", "modal dialog", "navigation bar",
                     "date picker", "button styling", "dark mode theme", "table pagination", "tooltip text"],
        "problems": ["overlaps other elements", "is misaligned", "does not render", "shows the wrong label",
                     "is cut off on small screens", "flickers when scrolling", "ignores keyboard focus",
                     "uses unreadable contrast", "does not close", "displays a typo"],
        "context": ["in Safari", "on screens narrower than 768px", "after resizing the window", "in the French locale",
                    "when zoomed to 200%", "in Firefox", "after the CSS refactor"],
    },
    "Data & Storage": {
        "subjects": ["CSV export", "nightly import job", "database migration", "report query", "sync service",
                     "backup restore", "record deduplication", "search index", "data warehouse load", "attachment storage"],
        "problems": ["drops rows", "writes duplicate records", "corrupts unicode characters", "times out on large tables",
                     "fails with a foreign key violation", "returns stale results", "truncates long fields",
                     "loses customer records", "produces mismatched totals", "skips the last batch"],
        "context": ["for tables over one million rows", "after the schema change", "when two jobs run at once",
                    "in the reporting replica", "for records created today", "since the Postgres upgrade"],
    },
    "Performance & Reliability": {
        "subjects": ["API gateway", "checkout service", "search endpoint", "background worker", "web server",
                     "cache cluster", "message queue", "notification service", "home page", "load balancer"],
        "problems": ["crashes under load", "has high latency", "runs out of memory", "restarts repeatedly",
                     "becomes unavailable", "leaks connections", "spikes CPU to 100%", "drops requests",
                     "responds with 503 errors", "hangs until the pod is killed"],
        "context": ["during peak traffic", "after the latest deploy", "every night around 2 AM", "in the east region",
                    "when the cache is cold", "under the load test", "since autoscaling was enabled"],
    },
    "Payments & Billing": {
        "subjects": ["invoice generation", "credit card charge", "refund flow", "subscription renewal", "tax calculation",
                     "payment webhook", "coupon code", "billing address form", "proration logic", "receipt email"],
        "problems": ["charges customers twice", "applies the wrong tax rate", "fails to send the receipt",
                     "declines valid cards", "renews cancelled subscriptions", "rounds amounts incorrectly",
                     "ignores the coupon discount", "creates an invoice with zero total", "never processes the refund",
                     "bills in the wrong currency"],
        "context": ["for annual plans", "for customers in Quebec", "when the plan is upgraded mid-cycle",
                    "with Stripe test cards", "for euro accounts", "since the pricing change"],
    },
    "API & Integrations": {
        "subjects": ["REST endpoint", "webhook delivery", "Jira connector", "GitHub integration", "Slack notifier",
                     "public API pagination", "rate limiter", "GraphQL schema", "partner SDK", "API key rotation"],
        "problems": ["returns a malformed JSON response", "ignores the page parameter", "retries forever",
                     "sends events out of order", "breaks backward compatibility", "rejects valid requests with 400",
                     "drops webhook payloads", "returns the wrong content type", "throttles internal clients",
                     "omits required fields"],
        "context": ["for API version 2", "after the third-party outage", "for partners using the SDK",
                    "when payloads exceed 1 MB", "for requests with unicode headers", "since the endpoint was renamed"],
    },
    "Security": {
        "subjects": ["file upload", "search field", "admin panel", "password storage", "API response",
                     "session cookie", "user profile page", "audit log", "access control check", "error page"],
        "problems": ["allows script injection", "is vulnerable to SQL injection", "exposes other users' data",
                     "leaks a stack trace with secrets", "lets regular users reach admin pages",
                     "stores secrets in plain text", "is missing the HttpOnly flag", "allows path traversal",
                     "skips the permission check", "logs passwords in clear text"],
        "context": ["reported by a penetration tester", "found during the security review",
                    "reproducible with a crafted request", "for any authenticated user", "on the public endpoint",
                    "flagged by the dependency scanner"],
    },
}

TEAMS = {
    "Authentication": "Identity",
    "User Interface": "Frontend",
    "Data & Storage": "Data Platform",
    "Performance & Reliability": "Platform / SRE",
    "Payments & Billing": "Billing",
    "API & Integrations": "Integrations",
    "Security": "Security",
}

IMPACT = {
    "Critical": ["Production is down for all customers.", "Every user is blocked and there is no workaround.",
                 "Customer data is being lost right now.", "This is a full outage affecting all regions.",
                 "Revenue is impacted and nobody can complete the flow."],
    "High": ["Many users are affected and there is no workaround.", "A major feature is broken for a large group of customers.",
             "Support is receiving many complaints about this.", "Key customers are blocked from finishing their work.",
             "This breaks an important workflow for most teams."],
    "Medium": ["Some users are affected but a workaround exists.", "It happens intermittently for a subset of accounts.",
               "Users can retry and it usually works the second time.", "A few customers reported it this week.",
               "The feature still works but behaves incorrectly."],
    "Low": ["This is a cosmetic issue with no functional impact.", "It is a minor annoyance that rarely happens.",
            "Only one internal user noticed it.", "Low priority, nice to fix when convenient.",
            "It does not block anyone."],
}
SEVERITY_WEIGHTS = {"Critical": 0.13, "High": 0.29, "Medium": 0.36, "Low": 0.22}

STEPS = ["Steps to reproduce: open the page, perform the action, observe the result.",
         "Reproduced twice in staging.", "Expected the operation to succeed.",
         "Attached screenshots to the original ticket.", "First noticed this morning.",
         "QA confirmed the behaviour on the latest build.", ""]


def make_ticket(rng, category, severity):
    spec = CATEGORIES[category]
    subject, problem, context = rng.choice(spec["subjects"]), rng.choice(spec["problems"]), rng.choice(spec["context"])
    title = f"{subject[0].upper()}{subject[1:]} {problem}"
    if rng.random() < 0.4:
        title += f" {context}"
    description = " ".join(part for part in (
        f"The {subject} {problem} {context}.",
        rng.choice(IMPACT[severity]),
        rng.choice(STEPS),
    ) if part)
    return title, description


def generate(count, rng, start_id=1):
    tickets = []
    categories = list(CATEGORIES)
    severities, weights = zip(*SEVERITY_WEIGHTS.items())
    for offset in range(count):
        category = categories[offset % len(categories)]
        severity = rng.choices(severities, weights)[0]
        title, description = make_ticket(rng, category, severity)
        label_cat, label_sev = category, severity
        if rng.random() < LABEL_NOISE:
            label_cat = rng.choice(categories)
        if rng.random() < LABEL_NOISE:
            label_sev = rng.choice(severities)
        tickets.append({
            "id": f"HIST-{start_id + offset}",
            "title": title,
            "description": description,
            "category": label_cat,
            "severity": label_sev,
            "team": TEAMS[label_cat],
        })
    rng.shuffle(tickets)
    return tickets


def jira_export(rng):
    """A small open-ticket export in the shape returned by Jira's /rest/api/2/search."""
    issues = []
    for number, (title, description) in enumerate(
        (make_ticket(rng, rng.choice(list(CATEGORIES)), rng.choices(*zip(*SEVERITY_WEIGHTS.items()))[0])
         for _ in range(10)), start=101):
        issues.append({
            "key": f"SEG-{number}",
            "fields": {
                "summary": title,
                "description": description,
                "status": {"name": "Open"},
                "reporter": {"displayName": rng.choice(["QA Bot", "Support Desk", "Field Engineer"])},
                "created": f"2026-11-{10 + number % 18:02d}T09:{number % 60:02d}:00.000-0500",
            },
        })
    # One issue carries real-looking logs so the log analyser has something to show.
    issues[0]["fields"]["summary"] = "Checkout service crashes under load during peak traffic"
    issues[0]["fields"]["description"] = (
        "The checkout service crashes under load during peak traffic. Many users are affected and there is no workaround.\n"
        "{noformat}\n"
        "2026-11-28 14:02:11 INFO  CheckoutController - request received\n"
        "2026-11-28 14:02:12 ERROR PaymentClient - java.net.SocketTimeoutException: Read timed out after 30000 ms\n"
        "2026-11-28 14:02:12 ERROR CheckoutController - Request 8812 failed: HTTP 503\n"
        "2026-11-28 14:02:15 FATAL JVM - java.lang.OutOfMemoryError: Java heap space\n"
        "{noformat}"
    )
    return {"startAt": 0, "maxResults": 50, "total": len(issues), "issues": issues}


def github_issues(rng):
    """A small export in the shape returned by GitHub's GET /repos/{owner}/{repo}/issues."""
    items = []
    for number in range(41, 49):
        category = rng.choice(list(CATEGORIES))
        severity = rng.choices(*zip(*SEVERITY_WEIGHTS.items()))[0]
        title, description = make_ticket(rng, category, severity)
        items.append({
            "number": number,
            "title": title,
            "body": description,
            "state": "open",
            "user": {"login": rng.choice(["octo-dev", "qa-runner", "mobile-team"])},
            "labels": [{"name": "bug"}],
            "created_at": f"2026-11-{number - 20:02d}T15:00:00Z",
            "html_url": f"https://github.com/example-org/example-app/issues/{number}",
        })
    # GitHub also lists pull requests on this endpoint; the connector must skip them.
    items.append({"number": 49, "title": "Bump dependency versions", "body": "", "state": "open",
                  "user": {"login": "dependabot"}, "labels": [], "pull_request": {"url": "..."},
                  "created_at": "2026-11-29T15:00:00Z", "html_url": "https://github.com/example-org/example-app/pull/49"})
    return items


def main():
    rng = random.Random(SEED)
    OUT.mkdir(exist_ok=True)
    historical = generate(700, rng)
    (OUT / "historical_tickets.json").write_text(json.dumps(historical, indent=1) + "\n", encoding="utf-8")
    (OUT / "jira_export.json").write_text(json.dumps(jira_export(rng), indent=1) + "\n", encoding="utf-8")
    (OUT / "github_issues.json").write_text(json.dumps(github_issues(rng), indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {len(historical)} historical tickets and sample Jira/GitHub exports to {OUT}")


if __name__ == "__main__":
    main()
