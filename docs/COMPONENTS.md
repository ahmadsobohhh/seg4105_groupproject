# Software Components

| Component | Path | Responsibility | Depends on |
| --- | --- | --- | --- |
| Web UI | `web/index.html`, `web/app.js`, `web/style.css` | Sign-in, report form, triage queue, review screen, dashboard, model page | Browser, Fetch API |
| HTTP server and API | `app.py` | Routes, JSON parsing, session cookies, permission checks, security headers | `triage.service`, `triage.auth` |
| Application service | `triage/service.py` | Submit, import, review, retrain, routing updates, metrics | engine, store, connectors, llm |
| Triage engine | `triage/engine.py` | Classification, severity, routing, duplicates, summary, log analysis, evaluation | `triage.ml` |
| ML toolkit | `triage/ml.py` | Tokeniser, Naive Bayes with explanations, TF-IDF similarity | Python standard library |
| Persistence | `triage/store.py` | SQLite schema and queries | SQLite |
| Authentication | `triage/auth.py` | Password hashing, roles and permissions, login throttling, demo users | hashlib, secrets |
| Connectors | `triage/connectors.py` | Jira and GitHub import (live or sample), Jira update payload | urllib |
| LLM summary | `triage/llm.py` | Optional LLM summary with automatic fallback | urllib |
| Data generator | `tools/generate_sample_data.py` | Deterministic synthetic training corpus and tracker exports | — |
| Tests | `tests/` | Unit, integration and end-to-end API tests | unittest |
| Container and CI | `Dockerfile`, `.github/workflows/` | Image build, tests and smoke tests on every push, Docker Hub publishing | Docker, GitHub Actions |

## HTTP API

All `/api` routes except login require a session. Mutating requests must send `Content-Type: application/json`.

| Method and path | Role | Purpose |
| --- | --- | --- |
| `GET /health` | public | Liveness check |
| `POST /api/login`, `POST /api/logout`, `GET /api/me` | any | Session management |
| `POST /api/tickets` | reporter+ | Submit a report; returns the stored ticket with its AI recommendation |
| `POST /api/preview` | reporter+ | Triage without saving |
| `GET /api/tickets?status=` | reporter+ | Reporters get their own tickets, others get all |
| `GET /api/tickets/{id}` | reporter+ | Ticket detail |
| `POST /api/tickets/{id}/review` | triager+ | `approve`, `correct` (category, severity, team) or `duplicate` (duplicate_of) |
| `GET /api/tickets/{id}/jira-payload` | triager+ | The Jira field update for a reviewed ticket |
| `POST /api/import` | triager+ | `{"source": "jira" \| "github"}` |
| `GET /api/model` | triager+ | Training runs, routing rules, reviewer feedback |
| `GET /api/metrics`, `GET /api/audit` | manager | Dashboard figures and audit trail |
| `POST /api/model/retrain` | manager | Retrain on history plus reviewed tickets |
| `PUT /api/routing` | manager | Update category → team rules |

## Data model

`tickets` (report, source, AI recommendation as JSON, status, final human labels, reviewer), `feedback` (each AI value a reviewer overrode), `routing_rules`, `model_runs` (evaluation per training run), `users`, `sessions`, `audit_log`.
