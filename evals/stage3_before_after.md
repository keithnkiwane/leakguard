# Stage 3 before/after metrics (SYNTHETIC; before = Stage 2, commit 82defdb; all numbers from eval runs)

The engine was not changed in Stage 3. Differences below floating-point noise (relative 1e-12) count as identical.

## Telecom full pipeline: LeakGuard vs baseline

| Dataset | System | Precision | FP records | Alerts per true leak | Analyst hours | Caught loss | Identical |
|---|---|---|---|---|---|---|---|
| holdout | LeakGuard | 99.9% -> 99.9% | 78 -> 78 | 0.91 -> 0.91 | 5,637.6 -> 5,637.6 | 97.5% -> 97.5% | yes |
| holdout | Baseline | 18.2% -> 18.2% | 182,888 -> 182,888 | 3.03 -> 3.03 | 18,642.5 -> 18,642.5 | 96.5% -> 96.5% | yes |
| hard_dev | LeakGuard | 99.7% -> 99.7% | 210 -> 210 | 0.87 -> 0.87 | 5,647.4 -> 5,647.4 | 98.5% -> 98.5% | yes |
| hard_dev | Baseline | 23.0% -> 23.0% | 166,401 -> 166,401 | 2.79 -> 2.79 | 18,015.8 -> 18,015.8 | 95.9% -> 95.9% | yes |
| default | LeakGuard | 100.0% -> 100.0% | 85 -> 85 | 1.00 -> 1.00 | 15,032.4 -> 15,032.4 | 100.0% -> 100.0% | yes |
| default | Baseline | 62.2% -> 62.2% | 108,249 -> 108,249 | 1.59 -> 1.59 | 23,835.4 -> 23,835.4 | 99.0% -> 99.0% | yes |

## Live packs (SYNTHETIC samples)

| Pack | Precision | FP records | Alerts per true leak | Analyst hours | Alerts | Caught loss | Identical |
|---|---|---|---|---|---|---|---|
| telecom | 82.6% -> 82.6% | 38 -> 38 | 1.10 -> 1.10 | 18.2 -> 18.2 | 68 -> 68 | 99.7% -> 99.7% | yes |
| banking | 86.2% -> 86.2% | 13 -> 13 | 1.13 -> 1.13 | 7.8 -> 7.8 | 70 -> 70 | 97.7% -> 97.7% | yes |
| airports | 90.0% -> 90.0% | 20 -> 20 | 1.03 -> 1.03 | 16.6 -> 16.6 | 40 -> 40 | 93.8% -> 93.8% | yes |
| construction | 95.5% -> 95.5% | 5 -> 5 | 1.01 -> 1.01 | 9.2 -> 9.2 | 43 -> 43 | 99.1% -> 99.1% | yes |

**Result: all metrics identical.**
