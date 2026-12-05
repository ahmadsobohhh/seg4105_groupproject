# AI Software Bug Triage Platform

SEG4105 term project. The platform analyses incoming bug reports and recommends a **category**, **severity**, **owning team**, a **summary** (including pasted logs), and flags **possible duplicates**. A triage engineer approves, corrects, or merges every ticket — the AI assists, a human decides. Corrections are fed back into training.

| Scope capability | How it is implemented |
| --- | --- |
| Bug classification | Multinomial Naive Bayes on title + description, with confidence and the words that drove the decision |
| Duplicate detection | TF-IDF cosine similarity against existing tickets (threshold tuned on the historical corpus) |
| Severity estimation | Naive Bayes on the impact wording, plus explicit rules that can only raise severity (outages, data loss, security flaws, fatal log lines) |
| Team assignment | Routing rules (category → team) that managers can edit in the UI |
| Ticket and log summarisation | Extractive summary + structured log analysis (levels, exceptions, HTTP 5xx, time window); optional LLM summary |

Held-out accuracy on 140 unseen tickets: **category 97.9%, severity 93.6%, routing 97.9%** (proposal target: 90%). The Lab 8 keyword rules score 20.7% on the same tickets.

## Run it (Windows, macOS or Linux)

~~~bat
python app.py
~~~

Open http://localhost:8080. Python 3.12+ only — no packages to install.

| Demo account | Password | Can do |
| --- | --- | --- |
| `reporter` | `demo1234` | Submit bugs, see own reports and their triage status |
| `triager` | `demo1234` | Everything above + triage queue, review, import from Jira/GitHub |
| `manager` | `demo1234` | Everything above + dashboard, retrain model, edit routing rules |

Set `TRIAGE_DEMO_PASSWORD` to change the demo password. To reset all data, stop the server and delete the `data` folder.

See [docs/DEMO.md](docs/DEMO.md) for a step-by-step demo script.

## Run the tests

~~~bat
python -m unittest discover -s tests -t . -v
~~~

25 tests cover the ML toolkit, the triage engine (including the 90% accuracy target), log analysis, connectors, authentication, and the full HTTP workflow.

## Run with Docker

~~~bat
docker build -t seg4105-bug-triage:2.0 .
docker run --rm -p 127.0.0.1:8080:8080 seg4105-bug-triage:2.0
~~~

## Optional live integrations

| Variable | Effect |
| --- | --- |
| `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_JQL` | "Import from Jira" calls the real Jira REST API instead of the sample export |
| `GITHUB_REPO` (`owner/name`), `GITHUB_TOKEN` | "Import from GitHub" reads open `bug` issues from that repository |
| `ANTHROPIC_API_KEY`, `TRIAGE_LLM_MODEL` | Summaries are written by an LLM; falls back to the extractive summary on any error |

Without these, the connectors read `sample_data/jira_export.json` and `sample_data/github_issues.json`, which use the exact JSON shape of the real APIs. All data in this repository is synthetic (`python tools/generate_sample_data.py` regenerates it).

## Documentation

- [System architecture](docs/ARCHITECTURE.md)
- [Software components](docs/COMPONENTS.md)
- [Development methodology](docs/METHODOLOGY.md)
- [Demo script](docs/DEMO.md)
