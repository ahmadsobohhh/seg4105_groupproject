# System Architecture

## Architectural style

A layered, browser–server web application in a single Python process:

| Layer | Module | Responsibility |
| --- | --- | --- |
| Presentation | `web/` (HTML, CSS, vanilla JS) | Role-based single-page UI: report form, triage queue, review screen, dashboard, model page |
| HTTP / API | `app.py` | Routing, JSON validation, sessions, role checks, security headers |
| Application service | `triage/service.py` | The workflows of the context DFD: submit, import, review, retrain, metrics |
| Domain (AI) | `triage/engine.py`, `triage/ml.py` | The five triage capabilities and their evaluation |
| Integration | `triage/connectors.py`, `triage/llm.py` | Jira and GitHub connectors, optional LLM summaries |
| Persistence | `triage/store.py` | SQLite: tickets, AI output, human decisions, feedback, users, audit log |

## Component interaction

~~~mermaid
flowchart LR
    Reporter[Developer / bug reporter] -->|bug report, logs| UI[Web UI]
    Triager[Triage engineer] -->|review, corrections| UI
    Manager[Project manager] -->|retrain, routing rules| UI
    UI -->|JSON over HTTP| API[app.py HTTP API<br/>auth + RBAC]
    API --> SVC[TriageService]
    SVC --> ENG[TriageEngine<br/>classify · severity · route · dedupe · summarise]
    ENG --> ML[ml.py<br/>Naive Bayes · TF-IDF]
    SVC --> CONN[Connectors]
    CONN -->|ticket lookup| JIRA[(Jira / GitHub)]
    SVC <--> DB[(SQLite)]
    SVC -.optional.-> LLM[LLM API]
~~~

This mirrors the context data-flow diagram in Deliverable 1: the reporter sends reports and receives triage findings and status; the existing ticket system supplies existing tickets; the triage engineer receives recommendations and returns review and feedback.

## Triage pipeline

1. **Split** pasted logs (Jira `{noformat}`, Markdown fences, or timestamped log lines) from the prose.
2. **Classify** the category with Naive Bayes on the title (weighted twice) and description, using word and two-word features.
3. **Estimate severity** with a second Naive Bayes model trained on the description only, then apply rules that can only *raise* it.
4. **Route** to the team that owns the category.
5. **Find duplicates**: cosine similarity between TF-IDF vectors of the new report and existing tickets.
6. **Summarise**: the two most informative sentences plus a log digest (or an LLM summary when enabled).
7. **Flag for attention**: low confidence, Critical, security-sensitive, or possible duplicate.
8. **Store** the recommendation; the ticket waits in the queue until a human approves, corrects or merges it.

## Learning loop

Every approval or correction stores the final labels; every override is also logged in a `feedback` table. When a manager retrains, the models are rebuilt from the historical corpus **plus** every human-reviewed ticket, and a new hold-out evaluation is stored so accuracy is tracked over time.

## Architecture decisions

### ADR 01 — Interpretable classical ML instead of a large model for the core decisions
Naive Bayes and TF-IDF train in under a second on 700 tickets, need no GPU, API key or internet access, and can show *why* they decided (the evidence words). That directly mitigates Risk 1 (incorrect AI recommendations): the reviewer can see when a decision rests on weak evidence. An LLM is used only where it adds the most value — writing summaries — and is optional, with an automatic fallback.

### ADR 02 — Severity learned from the description only
Reporters describe impact ("no workaround", "all customers") in the body; the title names the symptom. Training the severity model on the title as well mixed symptom words into an impact decision. Measured on the hold-out set, description-only training raised severity accuracy from about 72% to 94%.

### ADR 03 — Rules may raise severity but never lower it
Some signals must not depend on wording learned from history: outages, data loss, injection and data-exposure flaws, fatal log lines. These set a minimum severity. A Medium XSS report is still triaged as High (Risk 2: data privacy and security).

### ADR 04 — Unigram TF-IDF for duplicates with a measured threshold
Duplicates are usually rewordings, and two-word features penalise rewording, so duplicate detection uses single words. The threshold was chosen by measuring all 79,800 pairs among 400 historical tickets, where tickets describing the same component and the same problem count as true duplicates:

| Threshold | Precision | Recall | False flags |
| --- | --- | --- | --- |
| 0.55 | 39% | 99% | 166 |
| **0.62** | **70%** | **95%** | **45** |
| 0.70 | 89% | 76% | 10 |

0.62 favours recall, because a missed duplicate costs a team duplicated work, while a false flag costs a reviewer a few seconds. Tickets from 0.40 up are listed as "related" so the reviewer can still merge near misses with one click.

### ADR 05 — Standard library only, SQLite storage
The whole platform runs with `python app.py` on any team member's laptop and in a 50 MB container. SQLite suits a single-server deployment; the store is isolated in one module, so moving to PostgreSQL would not affect the rest of the system.

### ADR 06 — Connectors with a live mode and a sample mode
The sample exports use exactly the JSON shape returned by the Jira and GitHub REST APIs, so the demo exercises the same parsing code as production. This addresses Risk 3 (integration difficulties) early, as the risk plan requires.

## Security design (Risk 2)

- Salted PBKDF2-SHA256 password hashes; random 256-bit session tokens stored only as SHA-256 hashes.
- `HttpOnly`, `SameSite=Strict` session cookies; JSON-only mutations, which also block cross-site request forgery.
- Role-based access control: reporters see only their own tickets; only managers retrain or change routing.
- Login throttling, request-size limits, length validation, parameterised SQL everywhere.
- Strict Content-Security-Policy with no inline scripts; the UI inserts all ticket text with `textContent`.
- Audit log of sign-ins, submissions, reviews, imports, retraining and rule changes.
- Errors return generic messages; stack traces stay in the server log.
- The container runs as a non-root user.
