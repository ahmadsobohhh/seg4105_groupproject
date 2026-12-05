"""Issue-tracker connectors (project deliverable: integration with Jira / GitHub).

Each connector turns the tracker's native JSON into the platform's common ticket shape:
    {"source", "external_ref", "title", "description", "reporter", "url"}

Live mode calls the real REST API when credentials are configured in environment variables.
Demo mode reads a saved export with exactly the same JSON shape from sample_data/, so the
parsing code exercised in the demo is the same code that runs against the live APIs.
"""

import base64
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "sample_data"
TIMEOUT = 15


def parse_jira(payload):
    tickets = []
    for issue in payload.get("issues", []):
        fields = issue.get("fields", {})
        description = fields.get("description") or ""
        if isinstance(description, dict):  # Jira Cloud v3 returns Atlassian Document Format
            description = _adf_text(description)
        tickets.append({
            "source": "jira",
            "external_ref": issue["key"],
            "title": (fields.get("summary") or "").strip()[:160],
            "description": description.strip()[:4000] or "(no description)",
            "reporter": (fields.get("reporter") or {}).get("displayName", "jira"),
            "url": issue.get("self", ""),
        })
    return tickets


def parse_github(payload):
    tickets = []
    for issue in payload:
        if "pull_request" in issue:  # the issues endpoint also lists pull requests
            continue
        tickets.append({
            "source": "github",
            "external_ref": f"#{issue['number']}",
            "title": issue.get("title", "").strip()[:160],
            "description": (issue.get("body") or "").strip()[:4000] or "(no description)",
            "reporter": (issue.get("user") or {}).get("login", "github"),
            "url": issue.get("html_url", ""),
        })
    return tickets


def _adf_text(node):
    if node.get("type") == "text":
        return node.get("text", "")
    parts = [_adf_text(child) for child in node.get("content", [])]
    return ("\n" if node.get("type") in ("doc", "paragraph", "codeBlock") else "").join(parts)


def _get_json(url, headers):
    request = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def fetch_jira():
    base, email, token = (os.environ.get(k) for k in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"))
    if base and email and token:
        jql = os.environ.get("JIRA_JQL", "issuetype = Bug AND statusCategory != Done ORDER BY created DESC")
        url = f"{base.rstrip('/')}/rest/api/2/search?" + urllib.parse.urlencode({"jql": jql, "maxResults": 50})
        auth = base64.b64encode(f"{email}:{token}".encode()).decode()
        return parse_jira(_get_json(url, {"Authorization": f"Basic {auth}"})), "live"
    return parse_jira(json.loads((SAMPLES / "jira_export.json").read_text(encoding="utf-8"))), "sample"


def fetch_github():
    repo, token = os.environ.get("GITHUB_REPO"), os.environ.get("GITHUB_TOKEN")
    if repo:
        url = f"https://api.github.com/repos/{repo}/issues?state=open&labels=bug&per_page=50"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return parse_github(_get_json(url, headers)), "live"
    return parse_github(json.loads((SAMPLES / "github_issues.json").read_text(encoding="utf-8"))), "sample"


CONNECTORS = {"jira": fetch_jira, "github": fetch_github}


def jira_update_payload(ticket):
    """The field update the platform would send back to Jira once a reviewer approves a ticket."""
    severity_to_priority = {"Critical": "Highest", "High": "High", "Medium": "Medium", "Low": "Low"}
    return {
        "fields": {
            "priority": {"name": severity_to_priority.get(ticket["final_severity"], "Medium")},
            "components": [{"name": ticket["final_team"]}],
            "labels": ["ai-triaged", ticket["final_category"].lower().replace(" & ", "-").replace(" ", "-")],
        },
        "update": {"comment": [{"add": {"body": f"Triaged by {ticket['reviewer']} with AI assistance: "
                                                f"{ticket['ai']['summary']}"}}]},
    }
