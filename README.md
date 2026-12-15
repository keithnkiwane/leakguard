# LeakGuard

> **All data in this repository is SYNTHETIC.** "Mano Telecom" is a fictional African mobile operator. No real customer, company, transaction or network is involved.

LeakGuard detects and helps recover **revenue leakage** at a prepaid-heavy mobile operator with mobile money.

Design rule: **detection is deterministic** (reconciliation rules + statistics). An LLM only explains the root cause and drafts the fix ticket. It never decides what is a leak.

## Status

| Phase | What | State |
|---|---|---|
| 1 | Synthetic data + ground truth (6 injected leak types) | **done** |
| 2 | Deterministic detectors + daily reconciliation | **done** ([docs/detectors.md](docs/detectors.md)) |
| 3 | Agent layer, read-only MCP server, append-only audit log | **done** ([docs/agent.md](docs/agent.md)) |
| 4 | Evals vs ground truth, baseline comparison, CI | **done** ([evals/results.md](evals/results.md), [evals/README.md](evals/README.md)) |
| 5 | FastAPI + Streamlit dashboard | not started |
| 6 | Case-study README, Docker, polish | not started |

Eval results (default and hard SYNTHETIC datasets): [evals/results.md](evals/results.md). The architecture diagram and full case study arrive in Phase 6.

## Phase 1: generate the data

```bash
make setup     # venv + duckdb, pandas, pytest
make data      # 50k subscribers x 90 days -> data/leakguard.duckdb + data/ground_truth.csv (~25 s)
make detect    # Phase 2: reconciliation + 6 detectors -> findings table, findings.json, recon_summary.md
make agent     # Phase 3: draft fix tickets (mock LLM, offline) + audit log -> data/agent/
make hard      # Phase 4: hard dataset -> data/hard/ (+ detectors)
make eval      # Phase 4: score default + hard -> evals/results.md, evals/recall_chart.svg
make test
```

`make sample` writes a small CSV sample (committed in `data/sample/`). Same seed + same config = identical output (tested).

Docs: [data dictionary](docs/data_dictionary.md), [noise vs leaks](docs/noise_vs_leaks.md).

## Layout

```
config/            default.toml (seed, volumes, noise and leak rates), small.toml (tests/sample)
src/leakguard/
  datagen/         Phase 1 generator (reference, subscribers, usage, rating, payments, momo, ledgers)
  leaks/           one injector per leak type (Phase 2 detectors will mirror these names)
  detectors/       Phase 2: one deterministic detector per leak type + runner (python -m leakguard.detectors)
  recon/           Phase 2: daily reconciliation mediation -> rating -> billing -> payment
  llm/             Phase 3: provider-agnostic LLM (mock default, openai, anthropic, xai)
  mcp/             Phase 3: read-only tools + minimal MCP stdio server
  agent/           Phase 3: investigation agent, tickets, human approval CLI
  audit/           Phase 3: append-only hash-chained audit log
  api/ dashboard/  placeholders for later phases
tests/             pytest
evals/             Phase 4
data/              generated data (git-ignored) + sample/
docs/
```
