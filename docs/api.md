# Phase 5: API and dashboard (SYNTHETIC data, Mano Telecom is fictional)

![Dashboard overview](screenshots/01_dashboard_overview.png)

## Run

    make data && make detect && make agent      # findings DB + draft tickets (once)
    LEAKGUARD_API_KEY=choose-a-key make api       # http://127.0.0.1:8000/docs
    LEAKGUARD_API_KEY=choose-a-key make dashboard # http://localhost:8501 (needs the API)

Environment: LEAKGUARD_DB (default data/leakguard.duckdb), LEAKGUARD_STATE (data/agent), LEAKGUARD_RESULTS
(evals/results.json), LEAKGUARD_API_KEY (enables POST /approve), LEAKGUARD_API_URL (dashboard to API, default 127.0.0.1:8000).

## Endpoints

| Method | Path | Notes |
|---|---|---|
| GET | /health | liveness, finding count |
| GET | /findings | filters leak_type, priority (P1-P4), status (draft/approved/rejected/sent/no_ticket); sort loss_desc / loss_asc / confidence_desc; limit (1-200) and offset |
| GET | /findings/{id} | finding, detector evidence (summary, SQL, sample rows), source rows from whitelisted columns, draft ticket |
| POST | /approve | body {ticket_id, approver, decision: approve or reject, note}; header X-API-Key. 401 without the key, 503 if the server has no key, 404 unknown ticket, 409 already decided, 422 for a machine approver name |
| GET | /metrics | money at risk by leak type, counts by priority and ticket status, recovered to date (estimated recovery of approved and sent tickets), eval summary from evals/results.json |

## Safety

- The findings DB is opened read-only (engine level). POST /approve touches only the agent state, through the same TicketStore
  and hash-chained audit log as the CLI; the response reports the audit entry count and whether the chain still verifies.
- Only a named human can decide (machine names such as agent or system are refused) and a ticket can be decided once.
- The dashboard never opens a database: it calls the API. It reads the key from LEAKGUARD_API_KEY and never displays it.
- No ticket is sent anywhere: sent means appended to a local outbox file.

## Screenshots

docs/screenshots/: 01 overview, 02 findings table, 03 evidence and ticket, 04 evaluation (holdout), 05 FastAPI /docs.
The sample-approvals figure in the screenshots includes 3 approvals and 1 rejection in sample approvals on SYNTHETIC sample data,
made only to populate the page.
