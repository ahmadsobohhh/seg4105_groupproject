# Development Methodology

## Software development lifecycle

The team used an **iterative, incremental** lifecycle that follows the 12-week plan in the proposal. Each increment produced a running system:

| Increment | Plan phase | Result |
| --- | --- | --- |
| 1 | Weeks 1–4: requirements and design | Proposal, scope statement, context DFD, risk analysis, RACI matrix |
| 2 (Lab 8) | Weeks 5–7: core platform | Browser form, HTTP API, SQLite, keyword rules, Docker image, CI smoke test |
| 3 | Weeks 8–9: AI triage | Naive Bayes classification and severity, TF-IDF duplicates, summaries and log analysis, hold-out evaluation |
| 4 | Week 10: integration | Jira and GitHub connectors, Jira update payload, optional LLM summaries |
| 5 | Weeks 11–12: testing and rollout | Authentication and roles, review workflow, feedback loop, dashboard, audit log, 25 automated tests |

Requirements were prioritised as the scope statement required: the five core capabilities first; anything else (for example writing back to Jira automatically) was deferred when it threatened the schedule.

## Version control and branching

GitHub Flow: `main` is always runnable; work happens on short-lived `feature/`, `fix/` or `docs/` branches, merged by pull request after review. Work is tracked in GitHub Issues with acceptance criteria.

## Definition of done

1. A teammate has reviewed the diff; only project files and synthetic data are included.
2. All automated tests pass locally and in CI.
3. The container builds, starts, and passes the smoke test.
4. Model changes do not drop any held-out accuracy below the 90% target.
5. README and affected documentation are updated.

## Testing and quality assurance

| Level | What is checked |
| --- | --- |
| Unit | Tokeniser, Naive Bayes, TF-IDF, log parser, password hashing, permissions, connector parsing |
| Model evaluation | 80/20 hold-out split of the historical corpus; category, severity and routing accuracy must be ≥ 90%, compared against the Lab 8 keyword baseline |
| Integration | Connectors with Jira (including Cloud rich-text format) and GitHub payloads; LLM success and failure paths |
| End-to-end API | Real HTTP server with a temporary database: login, throttling, role checks, submit, duplicate flag, correction, merge, Jira payload, retrain, routing change, validation errors |
| Container smoke test | GitHub Actions builds the image, signs in, submits the same report twice and checks the duplicate flag |
| User acceptance | Demo script in `docs/DEMO.md`, run by teammates in each role |

Model quality decisions were made from measurements, not guesses. Examples: severity moved to description-only features after the hold-out accuracy rose from about 72% to 94%, and the duplicate threshold was chosen from the similarity distribution of known non-duplicate pairs.
