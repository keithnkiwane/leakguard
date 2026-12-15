# Phase 2: detectors and reconciliation (SYNTHETIC data)

Detection is deterministic SQL plus simple statistics. No LLM, and no detector reads the ground-truth file (a test checks this).
Run everything: `make detect` (= `python -m leakguard.detectors --db data/leakguard.duckdb --out data`).
Outputs: `findings` + `recon_daily` + `recon_gaps` tables in the DuckDB file, `data/findings.json`, `data/recon_daily.csv`, `data/recon_summary.md`.

Each finding has: id, leak_type, affected_ids, estimated_loss_usd, confidence, evidence (the SQL used, sample rows, a short summary).
Confidence is a simple documented heuristic (share and volume of evidence), not a calibrated probability.

| Detector | Rule | Noise it must survive |
|---|---|---|
| unbilled | de-duplicated CDR outside the lag window with no billing record; a mediation file is flagged at >= 20 missing and >= 25% of its CDRs | duplicates, late CDRs, pending tail (lag 4 days), isolated misses |
| misrating | applied rate vs the plan rate x (1 - active promotion), tolerance 1%; grouped per subscriber | promotions, rate rounding |
| prepaid_mismatch | deduction vs billed amount for the same CDR, both in USD via exchange_rates, tolerance 2% | LRD vs USD, null fx_rate, deductions awaiting billing, postpaid (no deduction) |
| interconnect_bypass | SIM-day with >= 100 voice calls, avg <= 45 s, >= 80% unique called numbers; >= 3 such days | call-centre lines (volume but few unique numbers), null called numbers |
| float_mismatch | each float top-up needs a bank deposit within 2% (by reference, else agent + value date d/d+1 + amount); top-ups newer than 3 days ignored | T+1 value dates, LRD fx jitter, missing bank narrative |
| commission_abuse | (a) >= 10 cash-ins by one wallet at one agent in one day within 3 h; (b) same wallet cash-in then cash-out of the same amount within 60 min at one agent, >= 3 times per wallet, >= 2 wallets, >= 10 round trips per agent | busy agents with many customers, failed and duplicate transactions |

## Reconciliation

`recon_daily` (long) and `recon_gaps` (wide) hold, per day: records and USD at mediation (priced at the plan rate), rating (billing_records), billing (prepaid deductions + postpaid billing records) and payments (by payment date, shown as collections, not as a loss).
Days inside the lag window are marked `pending` and excluded from the headline loss figures.
