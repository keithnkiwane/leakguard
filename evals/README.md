# Evals (Phase 4)

**All data is SYNTHETIC.** Scores LeakGuard's detectors and agent against the generator's ground truth
(ground_truth.csv), on two datasets:

- default: config/default.toml (clear leaks, normal noise)
- hard: config/hard.toml (subtle and overlapping leaks, more noise; see the comments in that file)

- holdout: config/holdout.toml (new seed, leak parameters different from hard; see Phase 4b below)

## Phase 4b method: dev / holdout split

1. Phase 4: detectors were built on the default data only; hard was written to be harder and scored once.
2. Phase 4b treats **hard as the DEV set**. Only the SIM-box and commission detectors were changed, using general
   behavioural signals; dev ground truth was used only for per-leak-type aggregate scores (and split vs circular
   recall), never record by record.
   - SIM-box: score-based. A SIM-day with >= 20 outgoing calls gets a point each for unique-number ratio >= 0.5,
     >= 15 distinct numbers, >= 15% night calls (00:00-05:59) and voice >= 90% of events; 3 of 4 points on >= 3 days.
     Call centres (few numbers) and outbound telemarketing (office hours, normal SMS/data) score <= 2.
   - Commission: split batches use the whole day (no 3 h burst cap), need >= 5 cash-ins by one wallet at one agent
     that earn more commission than one cash-in of the total (structuring under the commission floor), and >= 2 batches
     per agent. Circular round trips: same amount back out within 12 h, >= 2 per wallet, >= 2 wallets, >= 6 per agent.
   - Dev iterations (aggregate dev scores): a "80% of parts below the floor break-even" rule (commission recall 30% of
     split records), then "excess commission >= 0.10 USD" (24%), then ">= 0.01 USD" (45%), which was kept.
3. **Detector code frozen at commit ec59313.** Then config/holdout.toml was written and committed (before generating
   it), generated, and scored once. Detectors were not changed after seeing holdout results.
4. The v1 detectors are kept in evals/legacy only to print the before/after table.

Not used (no such field in the data): incoming calls, cell/location id, A-number origin. Adding incoming calls to the
generator would be the next realistic SIM-box signal. Commission windows are calendar days, not a rolling 24 h; a
batch that runs past midnight is split in two. No A->B->C->A wallet-cycle detection (the generator has no P2P
cycles), and no agent-vs-peer baseline yet.

## Run

    PYTHONPATH=src:. .venv/bin/python -m leakguard.datagen --config config/hard.toml --out data/hard
    PYTHONPATH=src:. .venv/bin/python -m leakguard.detectors --db data/hard/leakguard.duckdb --out data/hard
    PYTHONPATH=src:. .venv/bin/python -m leakguard.datagen --config config/holdout.toml --out data/holdout
    PYTHONPATH=src:. .venv/bin/python -m evals.run --dataset default=data --dataset hard_dev=data/hard --dataset holdout=data/holdout

Writes evals/results.md, evals/results.json, evals/recall_chart.svg and evals/before_after_chart.svg (plain-Python SVG).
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
