# Demo Script (solution and source-code segment, about 5–6 minutes)

## Before recording

1. Stop any running server and delete the `data` folder so the demo starts empty.
2. Start the server with `python app.py` and open http://localhost:8080.
3. Open the code in your editor with these tabs ready: `triage/engine.py`, `triage/ml.py`, `triage/service.py`, `app.py`, `tests/test_api.py`.
4. Keep a terminal open in the repository folder for the tests.

## 1. Bring existing tickets in from Jira and GitHub (45 s) — *scope: integration*

- Sign in as **triager**.
- Click **Import from Jira**, then **Import from GitHub**. The toast reports 10 and 8 tickets.
- Say: *"Each imported ticket is triaged on arrival. The connectors parse the exact JSON that Jira's and GitHub's REST APIs return; with credentials in environment variables they call the live APIs."*
- Point at the queue: category with confidence, severity badge, team, and the **logs** flag on SEG-101.

## 2. A developer reports a bug (60 s) — *scope: the five capabilities*

- Sign out, sign in as **reporter**, open **Report a bug** and enter:
  - **Title:** `Checkout crashes every evening at peak traffic`
  - **Description:** `The checkout service crashes under heavy load during peak traffic every evening. Many users are affected and there is no workaround.`
  - **Logs:**
    ```
    2026-12-04 19:02:11 INFO  CheckoutController - request received
    2026-12-04 19:02:12 ERROR PaymentClient - java.net.SocketTimeoutException: Read timed out
    2026-12-04 19:02:15 FATAL JVM - java.lang.OutOfMemoryError: Java heap space
    2026-12-04 19:02:16 ERROR Gateway - Request 9921 failed: HTTP 503
    ```
- Submit. Walk down the findings: **Performance & Reliability** (with the evidence words), **High** severity (with the cues), routed to **Platform / SRE** by the routing rule, a **summary that includes the log digest**, and **Likely duplicate of #1 (73% similar)** — the Jira ticket imported a minute ago, worded differently.
- Open **My reports**: the reporter sees only their own tickets and their status (context DFD: "triage findings and status").

## 3. The triage engineer stays in control (75 s) — *scope: human decides*

- Sign in as **triager**, open the new ticket.
- Point at the **Needs careful review** banner and the confidence bars.
- Click **Close as duplicate** (the original ticket number is prefilled).
- Open another pending ticket (for example *Cache cluster hangs…*), change **Severity** to **Critical**, add the note *Customer escalation*, and click **Save correction**.
- Click **Preview Jira update**: the human decision becomes a Jira priority, component and labels.
- Approve one or two more tickets with the green button.

## 4. The manager's view and the learning loop (60 s) — *success measures*

- Sign in as **manager**, open **Dashboard**:
  - Held-out accuracy: **category 98%, severity 94%, routing 98%** against the 90% target (red line). The grey bar shows our Lab 8 keyword rules at **21%** on the same tickets.
  - Reviewer agreement with the AI, duplicates caught, open queue by severity and team, and the **audit trail**.
- Open **AI model**: the correction appears under *Reviewer corrections*. Click **Retrain with reviewer feedback** and point at the new training run (704 tickets).
- Optional: change a routing rule (for example *Payments & Billing → Revenue Engineering*) and save.

## 5. Source code that delivers the requirements (90–120 s)

| Show | File and function | Say |
| --- | --- | --- |
| The pipeline | `triage/engine.py` → `TriageEngine.triage()` | The five capabilities in order, each with confidence and evidence |
| The model | `triage/ml.py` → `NaiveBayes.predict_proba()` and `explain()` | Our own Naive Bayes; temperature and shrinkage so confidence is meaningful; `explain()` produces the "Why" words |
| Severity design | `engine.py` → `train()` comment and `SEVERITY_SIGNALS` | Severity learned from the description only (72% → 94%); rules can raise but never lower severity |
| Duplicates | `engine.py` → `similar_tickets()` and `DUPLICATE_THRESHOLD`; run `python tools/tune_duplicate_threshold.py` | Threshold chosen from measured precision and recall, not by guessing |
| Human in control | `triage/service.py` → `review()` and `retrain()` | Every override is stored as feedback and used at the next retrain |
| Security | `app.py` → `dispatch()`; `triage/auth.py` | Role checks on every route, hashed passwords and tokens, strict cookies and CSP |
| Tests | Terminal: `python -m unittest discover -s tests -t . -v` | 25 tests in about 2 seconds, including the 90% accuracy target and the full HTTP workflow |
