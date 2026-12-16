# LeakGuard: 2-minute walkthrough script

All sample data shown is SYNTHETIC. Working URL: https://leakguard-keith-442e.vercel.app

| Time | Screen | Say |
|---|---|---|
| 0:00-0:15 | Overview page | "This is LeakGuard. It finds money a business earned but never collected: unbilled work, wrong rates, unapproved waivers, unpaid invoices. It works across telecom billing, banking, airports and construction." |
| 0:15-0:30 | Overview, ledger chain | "Every industry is mapped onto one chain: agreements, events, charges, settlements. The same deterministic SQL rules run on all of them." |
| 0:30-0:50 | Analyze page, run the telecom billing sample | "I run the labeled synthetic sample live. Each finding shows the records, the estimated loss and the SQL behind it." |
| 0:50-1:05 | Result: overbilling risk, disputed, thresholds, as_of | "Overbilling is reported separately and never counted as recovery. Disputed charges are listed apart. The review date and thresholds are printed, so nothing is hidden." |
| 1:05-1:30 | Evaluation page, top table | "The key result: on the holdout a simple baseline finds about the same dollars, but with far lower precision and far more false alarms. So we judge precision and analyst workload, not just caught percent." |
| 1:30-1:45 | Evaluation page, per-rule table | "Per-rule results come first, with the number of incidents and confidence intervals, because one rule dominates the dollars." |
| 1:45-2:00 | API docs / terminal with curl | "Any system or AI agent can call the JSON API, upload CSVs and read llms.txt. It is deterministic, and uploaded files are processed in memory and not stored by the application." |
