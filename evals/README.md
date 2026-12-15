# Evals (Phase 4)

**All data is SYNTHETIC.** Scores LeakGuard's detectors and agent against the generator's ground truth
(ground_truth.csv), on two datasets:

- default: config/default.toml (clear leaks, normal noise)
- hard: config/hard.toml (subtle and overlapping leaks, more noise; see the comments in that file)

Detectors were built against the default data only. The hard config was written to be harder, then scored once;
detectors were not tuned on hard ground truth.

## Run

    PYTHONPATH=src:. .venv/bin/python -m leakguard.datagen --config config/hard.toml --out data/hard
    PYTHONPATH=src:. .venv/bin/python -m leakguard.detectors --db data/hard/leakguard.duckdb --out data/hard
    PYTHONPATH=src:. .venv/bin/python -m evals.run --dataset default=data --dataset hard=data/hard

Writes evals/results.md, evals/results.json and evals/recall_chart.svg (plain-Python SVG).
Options: --agent-top N --agent-random N (default 200 + 200), --judge PROVIDER (default mock), --out DIR.

## Detector metrics (per leak type, record level)

One unit = one affected record id (CDR, bill, deduction, float top-up or MoMo transaction, depending on the type).

| Metric | Definition |
|---|---|
| Precision | flagged records that are true leak records of that type / all flagged records |
| Recall | true leak records that were flagged / all true leak records of that type |
| FPR | flagged records that are not leak records / all non-leak records of that entity type |
| Est. loss of TP findings / true loss | sum of estimated_loss_usd of true-positive findings / true loss. A finding is a true positive when at least 50% of its ids are true leak ids. Can exceed 100% if the estimate is high. |
| Caught true loss | sum over incidents of (true loss x share of the incident's records flagged) / true loss |

## Naive baseline (evals/baseline.py)

What a simple threshold rule set would catch, with no reconciliation logic:

- unbilled: CDRs with no billing record (no late-arrival tolerance)
- misrating / prepaid: billed or deducted amount differs from the expected amount by more than 5%
- interconnect bypass: subscriber with more than 30 outgoing calls on any day
- float: top-up minus same-day bank deposit greater than 5 USD
- commission: agent daily commission above 3x its median and above 2 USD

## Agent metrics (sample: top 200 findings by loss + 200 seeded random)

- Matched a real incident: the finding's ids overlap a ground-truth incident of the same type.
- Root cause correct (deterministic rubric): the ticket states the mechanism in the incident's notes, e.g. the right
  mediation file; wrong plan vs rate-table error and the direction; under vs over deduction and a ratio within 0.05;
  SIM-box with the right subscriber; missing vs short bank deposit; split vs circular commission with the right agent.
- Actionable (deterministic rubric, all required): owner team right for the true leak type; at least 3 concrete
  steps (4+ words each); has an amount (estimated loss and recovery); references evidence (sample ids, and names the
  subscriber, agent or file).
- LLM judge: the same ticket plus the ground-truth notes go through the provider layer (leakguard.llm). The default
  mock judge is a keyword-overlap heuristic (lenient; we report its agreement with the rubric). Use --judge xai /
  openai / anthropic with an API key for a real model; on error the run falls back to the mock.
