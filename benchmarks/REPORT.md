# LeakGuard: real public data benchmark (NYC TLC Yellow Taxi, January 2025)

Engine commit tested: `250a5eda59a9425655cc8bcedd249f2d48c06f8d`. Universal engine with the telecom pack's default rules TEL-01..TEL-04 and default tolerances. Nothing was tuned.

## Data

| Item | Value |
|---|---|
| Dataset | NYC Taxi & Limousine Commission Yellow Taxi Trip Records, January 2025 |
| Source | https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-01.parquet |
| Downloaded | 2026-12-19 |
| Rows in file | 3,475,226 |
| Slice | pick-ups on 2025-01-06: 80,126 rows (1,969 negative reversal rows) |
| Mapped trips (events and charges) | 78,157 |

## Mapping

See the docstring of `benchmarks/benchmark_leakguard_nyc_taxi.py`. In short: each non-negative trip row becomes one event and one charge; the charge amount is `fare_amount`; JFK flat-fare trips (RatecodeID 2) are checked against the published $70 flat fare; a positive trip that has a matching negative reversal row is `reversed`; payment_type 3 (No charge) is `waived` with no approver; payment_type 4 (Dispute) is `disputed`. Review date `as_of` = 2025-01-31.

## Command

Run from the repo root. `benchmarks/download_data.sh` writes the raw parquet to `benchmarks/data/` (not committed). The benchmark script reads that file and writes generated output under `benchmarks/results/` (gitignored).

```bash
bash benchmarks/download_data.sh
python benchmarks/benchmark_leakguard_nyc_taxi.py
```

## Results (from committed `benchmarks/leakguard_nyc_results.json`)

The table below is the committed summary. A re-run writes the same summary to generated `benchmarks/results/leakguard_nyc_results.json`, plus mapped CSVs and findings under `benchmarks/results/`.

| Rule | Records flagged | Estimated USD | Independent pandas cross-check |
|---|---|---|---|
| TEL-01 Unbilled (reversed trips) | 1,314 | 30,842.39 | 1,314 reversed trips in mapping |
| TEL-03 Waiver without approval (No charge) | 263 | 4,291.21 | 263 payment_type 3 trips, not reversed |
| TEL-02 Mis-rated / TEL-02-OVER overbilling (JFK $70 fare) | 0 | 0 | 0 of 3,366 JFK trips had a fare below $70 |
| TEL-04 Uncollected | 0 | 0 | not applicable (no interconnect item, no settlements ledger) |

Total recoverable: 4 findings (grouped by vendor), 1,577 records, 35,133.60 USD estimated. Charge statuses: 76,323 billed, 1,314 reversed, 263 waived, 257 disputed. Engine time 0.21 s; total runtime 1.37 s.

## What this proves

- The engine runs unchanged on a real public billing-style file mapped onto its canonical chain, and its record counts match an independent count of the same conditions in the raw rows.
- It surfaces reversed trips and "No charge" trips with no recorded approver for a reviewer to check.

## Caveats

- The TLC file has no labels, so there is no precision/recall. The flagged records are review candidates, not confirmed lost revenue: reversals and no-charge trips can be legitimate (corrections, refunds, authorised free rides).
- 655 negative rows had no positive twin inside the one-day slice (the original trip may be on another day); they were not mapped.
- Metered (non-JFK) trips have no independent tariff in the file, so their expected amount is the recorded meter fare and the rate rule cannot flag them by design.
- The 257 disputed trips are not shown in the engine's disputed report, because that report only covers uncollected-type rules and TEL-04 applies to interconnect only.
- Component totals (`total_amount` vs the sum of surcharges) were not used: in this file the `extra` and `congestion_surcharge` columns overlap for many rows, so mismatches there would mostly be a column-definition artefact.
