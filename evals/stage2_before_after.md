# Stage 2 before/after metrics (SYNTHETIC; before = commit 0ceb30b; all numbers from eval runs)

Definitions: precision = true leak records / flagged records; FP = flagged records that are not true leak records; alerts per true leak = flagged records / true leak records; analyst hours = flagged records x 5 min / 60 (ASSUMPTION).

## Telecom full pipeline: LeakGuard vs baseline

| Dataset | System | Precision | FP records | Alerts per true leak | Analyst hours | Caught loss |
|---|---|---|---|---|---|---|
| holdout | LeakGuard | 99.9% -> 99.9% | 78 -> 78 | 0.91 -> 0.91 | 5,637.6 -> 5,637.6 | 97.5% -> 97.5% |
| holdout | Baseline | 18.2% -> 18.2% | 182,888 -> 182,888 | 3.03 -> 3.03 | 18,642.5 -> 18,642.5 | 96.5% -> 96.5% |
| hard_dev | LeakGuard | 99.7% -> 99.7% | 210 -> 210 | 0.87 -> 0.87 | 5,647.4 -> 5,647.4 | 98.5% -> 98.5% |
| hard_dev | Baseline | 23.0% -> 23.0% | 166,401 -> 166,401 | 2.79 -> 2.79 | 18,015.8 -> 18,015.8 | 95.9% -> 95.9% |
| default | LeakGuard | 100.0% -> 100.0% | 85 -> 85 | 1.00 -> 1.00 | 15,032.4 -> 15,032.4 | 100.0% -> 100.0% |
| default | Baseline | 62.2% -> 62.2% | 108,249 -> 108,249 | 1.59 -> 1.59 | 23,835.4 -> 23,835.4 | 99.0% -> 99.0% |

## Holdout per rule (LeakGuard), incidents and Wilson 95% CI for recall

| Rule | Incidents before -> after | Precision | Recall | Recall 95% CI (after) | True loss USD after | Share of true loss |
|---|---|---|---|---|---|---|
| unbilled_usage | 18 -> 18 | 100.0% -> 100.0% | 88.4% -> 88.4% | 87.8% - 88.9% | 1,444.59 | 19.8% |
| interconnect_bypass | 20 -> 20 | 99.7% -> 99.7% | 100.0% -> 100.0% | 100.0% - 100.0% | 3,332.26 | 45.7% |
| misrating | 1500 -> 1500 | 100.0% -> 100.0% | 99.7% -> 99.7% | 99.6% - 99.8% | 52.94 | 0.7% |
| prepaid_mismatch | 852 -> 852 | 100.0% -> 100.0% | 70.7% -> 70.7% | 69.8% - 71.7% | 29.98 | 0.4% |
| float_mismatch | 70 -> 70 | 97.2% -> 97.2% | 100.0% -> 100.0% | 94.8% - 100.0% | 2,218.14 | 30.4% |
| commission_abuse | 27 -> 27 | 100.0% -> 100.0% | 54.8% -> 54.8% | 53.3% - 56.2% | 217.56 | 3.0% |

## Live packs (SYNTHETIC samples): workload, before -> after

| Pack | Precision | FP records | Alerts per true leak | Analyst hours | Alerts | Caught loss | True loss USD |
|---|---|---|---|---|---|---|---|
| telecom (Telecom billing) | 85.3% -> 82.6% | 30 -> 38 | 1.03 -> 1.10 | 17.0 -> 18.2 | 74 -> 68 | 84.1% -> 99.7% | 10,582.18 -> 6,181.42 |
| banking (Banking) | 86.6% -> 86.2% | 13 -> 13 | 1.15 -> 1.13 | 8.1 -> 7.8 | 68 -> 70 | 100.0% -> 97.7% | 2,106.91 -> 1,885.21 |
| airports (Airports) | 89.7% -> 90.0% | 21 -> 20 | 1.04 -> 1.03 | 16.9 -> 16.6 | 42 -> 40 | 94.6% -> 93.8% | 201,731.30 -> 200,829.48 |
| construction (Construction) | 95.5% -> 95.5% | 5 -> 5 | 1.01 -> 1.01 | 9.2 -> 9.2 | 48 -> 43 | 97.7% -> 99.1% | 265,167.23 -> 261,813.06 |

## Live packs per rule, before -> after

| Pack | Rule | Incidents | Precision | Recall | Recall 95% CI (after) | Caught loss |
|---|---|---|---|---|---|---|
| telecom | TEL-01 Unbilled usage | 77 -> 77 | 78.1% -> 73.3% | 97.4% -> 96.1% | 89.2% - 98.7% | 98.7% -> 96.2% |
| telecom | TEL-02 Mis-rated usage | 76 -> 75 | 85.7% -> 84.3% | 71.0% -> 78.7% | 68.1% - 86.4% | 99.7% -> 99.8% |
| telecom | TEL-03 Credits / waivers without approval | 37 -> 37 | 100.0% -> 100.0% | 100.0% -> 100.0% | 90.6% - 100.0% | 100.0% -> 100.0% |
| telecom | TEL-04 Interconnect / wholesale not collected | 9 -> 10 | 100.0% -> 100.0% | 88.9% -> 100.0% | 72.2% - 100.0% | 82.8% -> 100.0% |
| telecom | TEL-02-OVER Mis-rated usage (overbilling risk) | new -> 27 | new -> 100.0% | new -> 96.3% | 81.7% - 99.3% | new -> 97.8% |
| telecom | overbilling risk: 17 findings, USD 18.63 (not in recovery); disputed excluded: 3 charges, USD 1,843.72 open | | | | | |
| banking | BNK-01 Unapplied fees | 27 -> 27 | 79.4% -> 78.1% | 100.0% -> 92.6% | 76.6% - 97.9% | 100.0% -> 92.4% |
| banking | BNK-02 Waived fees without approval | 20 -> 20 | 100.0% -> 100.0% | 100.0% -> 100.0% | 83.9% - 100.0% | 100.0% -> 100.0% |
| banking | BNK-03 Interest / rate mismatch | 10 -> 10 | 90.9% -> 90.9% | 100.0% -> 100.0% | 72.2% - 100.0% | 100.0% -> 100.0% |
| banking | BNK-04 FX spread leak | 20 -> 20 | 80.0% -> 80.0% | 100.0% -> 100.0% | 83.9% - 100.0% | 100.0% -> 100.0% |
| banking | BNK-05 Dormant-account fees not charged | 7 -> 6 | 100.0% -> 100.0% | 100.0% -> 100.0% | 61.0% - 100.0% | 100.0% -> 100.0% |
| banking | BNK-03-OVER Interest / rate mismatch (overbilling risk) | new -> 2 | new -> 100.0% | new -> 100.0% | 34.2% - 100.0% | new -> 100.0% |
| banking | BNK-04-OVER FX spread leak (overbilling risk) | new -> 5 | new -> 100.0% | new -> 100.0% | 56.5% - 100.0% | new -> 100.0% |
| banking | overbilling risk: 6 findings, USD 198.41 (not in recovery); disputed excluded: 0 charges, USD 0.00 open | | | | | |
| airports | AIR-01 Unbilled landing, parking and passenger fees | 62 -> 62 | 76.0% -> 76.9% | 91.9% -> 96.8% | 89.0% - 99.1% | 91.6% -> 93.4% |
| airports | AIR-02 Concession revenue-share under-reported | 9 -> 9 | 100.0% -> 100.0% | 77.8% -> 77.8% | 45.3% - 93.7% | 98.0% -> 98.6% |
| airports | AIR-03 Ground handling under-billed | 32 -> 32 | 91.2% -> 93.9% | 96.9% -> 96.9% | 84.3% - 99.5% | 99.9% -> 99.8% |
| airports | AIR-04 Airline charges not collected | 92 -> 91 | 100.0% -> 100.0% | 94.6% -> 89.0% | 80.9% - 93.9% | 97.2% -> 93.0% |
| airports | AIR-03-OVER Ground handling under-billed (overbilling risk) | new -> 6 | new -> 100.0% | new -> 100.0% | 61.0% - 100.0% | new -> 100.0% |
| airports | overbilling risk: 5 findings, USD 844.55 (not in recovery); disputed excluded: 31 charges, USD 42,611.59 open | | | | | |
| construction | CON-01 Unbilled change orders | 11 -> 11 | 100.0% -> 100.0% | 100.0% -> 100.0% | 74.1% - 100.0% | 100.0% -> 100.0% |
| construction | CON-02 Unbilled T&M hours | 41 -> 41 | 92.7% -> 92.7% | 92.7% -> 92.7% | 80.6% - 97.5% | 91.8% -> 96.8% |
| construction | CON-03 Retention not collected | 4 -> 4 | 100.0% -> 100.0% | 100.0% -> 100.0% | 51.0% - 100.0% | 100.0% -> 100.0% |
| construction | CON-04 Materials markup missed | 42 -> 42 | 95.3% -> 95.3% | 97.6% -> 97.6% | 87.7% - 99.6% | 99.6% -> 99.8% |
| construction | CON-05 Progress billing lag | 12 -> 11 | 100.0% -> 100.0% | 100.0% -> 100.0% | 74.1% - 100.0% | 100.0% -> 100.0% |
| construction | CON-04-OVER Materials markup missed (overbilling risk) | new -> 10 | new -> 100.0% | new -> 90.0% | 59.6% - 98.2% | new -> 98.1% |
| construction | overbilling risk: 7 findings, USD 13,818.79 (not in recovery); disputed excluded: 0 charges, USD 0.00 open | | | | | |

## Tolerance sweep (live packs, after; from site/reports/evaluation.json)

| Pack | Rule | tolerance_pct | Flagged | FP records | Precision | Recall |
|---|---|---|---|---|---|---|
| telecom | TEL-02 | 0% | 100 | 41 | 59.0% | 78.7% |
| telecom | TEL-02 | 0.5% | 87 | 28 | 67.8% | 78.7% |
| telecom | TEL-02 | 1% (configured) | 70 | 11 | 84.3% | 78.7% |
| telecom | TEL-02 | 2% | 70 | 11 | 84.3% | 78.7% |
| telecom | TEL-02 | 5% | 67 | 8 | 88.1% | 78.7% |
| telecom | TEL-02 | 10% | 53 | 0 | 100.0% | 70.7% |
| telecom | TEL-02-OVER | 0% | 26 | 0 | 100.0% | 96.3% |
| telecom | TEL-02-OVER | 0.5% | 26 | 0 | 100.0% | 96.3% |
| telecom | TEL-02-OVER | 1% (configured) | 26 | 0 | 100.0% | 96.3% |
| telecom | TEL-02-OVER | 2% | 26 | 0 | 100.0% | 96.3% |
| telecom | TEL-02-OVER | 5% | 26 | 0 | 100.0% | 96.3% |
| telecom | TEL-02-OVER | 10% | 24 | 0 | 100.0% | 88.9% |
| telecom | TEL-04 | 0% | 22 | 12 | 45.5% | 100.0% |
| telecom | TEL-04 | 0.5% | 10 | 0 | 100.0% | 100.0% |
| telecom | TEL-04 | 1% (configured) | 10 | 0 | 100.0% | 100.0% |
| telecom | TEL-04 | 2% | 10 | 0 | 100.0% | 100.0% |
| telecom | TEL-04 | 5% | 10 | 0 | 100.0% | 100.0% |
| telecom | TEL-04 | 10% | 10 | 0 | 100.0% | 100.0% |
| banking | BNK-03 | 0% | 18 | 8 | 55.6% | 100.0% |
| banking | BNK-03 | 0.5% | 14 | 4 | 71.4% | 100.0% |
| banking | BNK-03 | 1% (configured) | 11 | 1 | 90.9% | 100.0% |
| banking | BNK-03 | 2% | 11 | 1 | 90.9% | 100.0% |
| banking | BNK-03 | 5% | 10 | 1 | 90.0% | 90.0% |
| banking | BNK-03 | 10% | 8 | 0 | 100.0% | 80.0% |
| banking | BNK-03-OVER | 0% | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-03-OVER | 0.5% | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-03-OVER | 1% (configured) | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-03-OVER | 2% | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-03-OVER | 5% | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-03-OVER | 10% | 2 | 0 | 100.0% | 100.0% |
| banking | BNK-04 | 0% | 50 | 30 | 40.0% | 100.0% |
| banking | BNK-04 | 0.5% | 33 | 13 | 60.6% | 100.0% |
| banking | BNK-04 | 1% (configured) | 25 | 5 | 80.0% | 100.0% |
| banking | BNK-04 | 2% | 25 | 5 | 80.0% | 100.0% |
| banking | BNK-04 | 5% | 22 | 4 | 81.8% | 90.0% |
| banking | BNK-04 | 10% | 15 | 0 | 100.0% | 75.0% |
| banking | BNK-04-OVER | 0% | 5 | 0 | 100.0% | 100.0% |
| banking | BNK-04-OVER | 0.5% | 5 | 0 | 100.0% | 100.0% |
| banking | BNK-04-OVER | 1% (configured) | 5 | 0 | 100.0% | 100.0% |
| banking | BNK-04-OVER | 2% | 5 | 0 | 100.0% | 100.0% |
| banking | BNK-04-OVER | 5% | 5 | 0 | 100.0% | 100.0% |
| banking | BNK-04-OVER | 10% | 3 | 0 | 100.0% | 60.0% |
| airports | AIR-02 | 0% | 38 | 29 | 23.7% | 100.0% |
| airports | AIR-02 | 0.5% | 24 | 15 | 37.5% | 100.0% |
| airports | AIR-02 | 1% | 9 | 0 | 100.0% | 100.0% |
| airports | AIR-02 | 2% (configured) | 7 | 0 | 100.0% | 77.8% |
| airports | AIR-02 | 5% | 7 | 0 | 100.0% | 77.8% |
| airports | AIR-02 | 10% | 2 | 0 | 100.0% | 22.2% |
| airports | AIR-03 | 0% | 61 | 29 | 52.5% | 100.0% |
| airports | AIR-03 | 0.5% | 42 | 10 | 76.2% | 100.0% |
| airports | AIR-03 | 1% (configured) | 33 | 2 | 93.9% | 96.9% |
| airports | AIR-03 | 2% | 32 | 2 | 93.8% | 93.8% |
| airports | AIR-03 | 5% | 29 | 2 | 93.1% | 84.4% |
| airports | AIR-03 | 10% | 23 | 0 | 100.0% | 71.9% |
| airports | AIR-03-OVER | 0% | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-03-OVER | 0.5% | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-03-OVER | 1% (configured) | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-03-OVER | 2% | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-03-OVER | 5% | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-03-OVER | 10% | 6 | 0 | 100.0% | 100.0% |
| airports | AIR-04 | 0% | 224 | 143 | 36.2% | 89.0% |
| airports | AIR-04 | 0.5% | 81 | 0 | 100.0% | 89.0% |
| airports | AIR-04 | 1% (configured) | 81 | 0 | 100.0% | 89.0% |
| airports | AIR-04 | 2% | 80 | 0 | 100.0% | 87.9% |
| airports | AIR-04 | 5% | 78 | 0 | 100.0% | 85.7% |
| airports | AIR-04 | 10% | 77 | 0 | 100.0% | 84.6% |
| construction | CON-03 | 0% | 4 | 0 | 100.0% | 100.0% |
| construction | CON-03 | 0.5% | 4 | 0 | 100.0% | 100.0% |
| construction | CON-03 | 1% (configured) | 4 | 0 | 100.0% | 100.0% |
| construction | CON-03 | 2% | 4 | 0 | 100.0% | 100.0% |
| construction | CON-03 | 5% | 4 | 0 | 100.0% | 100.0% |
| construction | CON-03 | 10% | 4 | 0 | 100.0% | 100.0% |
| construction | CON-04 | 0% | 67 | 25 | 62.7% | 100.0% |
| construction | CON-04 | 0.5% | 54 | 12 | 77.8% | 100.0% |
| construction | CON-04 | 1% (configured) | 43 | 2 | 95.3% | 97.6% |
| construction | CON-04 | 2% | 39 | 2 | 94.9% | 88.1% |
| construction | CON-04 | 5% | 36 | 2 | 94.4% | 81.0% |
| construction | CON-04 | 10% | 23 | 0 | 100.0% | 54.8% |
| construction | CON-04-OVER | 0% | 9 | 0 | 100.0% | 90.0% |
| construction | CON-04-OVER | 0.5% | 9 | 0 | 100.0% | 90.0% |
| construction | CON-04-OVER | 1% (configured) | 9 | 0 | 100.0% | 90.0% |
| construction | CON-04-OVER | 2% | 9 | 0 | 100.0% | 90.0% |
| construction | CON-04-OVER | 5% | 8 | 0 | 100.0% | 80.0% |
| construction | CON-04-OVER | 10% | 4 | 0 | 100.0% | 40.0% |
