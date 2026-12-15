# Phase 3: agent layer and audit trail (SYNTHETIC data)

The detectors decide what is a leak. The agent only explains it and drafts a fix ticket, and a human must approve the ticket before it is "sent".

## Flow for one finding
1. **Evidence** through read-only tools: `get_finding`, `get_evidence_rows`, plus `get_subscriber_summary`, `get_rate_plan`, `get_agent_summary` or `get_recon_day` depending on the finding. Every call is audited.
2. **Explanation.** The LLM gets the facts as JSON and returns `{title, root_cause, steps}`. If its output is unusable, the agent falls back to the deterministic template and logs `llm_output_rejected`. The finding stands either way.
3. **Deterministic fields** (the LLM is not involved):
   - Priority comes from the estimated loss: P1 >= 100 USD, P2 >= 25, P3 >= 5, P4 below that.
   - Owner team comes from the leak type.
   - Estimated recovery is the loss times a documented share per leak type: unbilled 80%, misrating 50%, prepaid 30%, SIM-box 0% (past bypass is lost; blocking stops future loss), float 90%, commission 70%. These shares are assumptions.
4. The ticket is saved as a **draft**.

Commands:

```bash
python -m leakguard.agent run --top 50          # mock provider by default; --provider openai|anthropic|xai
python -m leakguard.agent list --status draft
python -m leakguard.agent approve <ticket_id> --by "<name>" --note "checked"
python -m leakguard.agent send <ticket_id> --by "<name>"    # refused unless approved; writes data/agent/outbox.jsonl only
python -m leakguard.agent reject <ticket_id> --by "<name>" --note "why"
python -m leakguard.agent verify-audit
```

## LLM layer (`src/leakguard/llm/`)
There is one interface, `complete(system, user) -> LLMResult(text, provider, model)`. The providers are `mock` (the default: offline and deterministic), `openai`, `anthropic` and `xai`. Real providers use plain `urllib` HTTP calls with temperature 0. The provider is chosen with `LEAKGUARD_LLM_PROVIDER`, keys are read only from env vars, and the variables are listed in `.env.example`.

## Tools and MCP server (`src/leakguard/mcp/`)
- **Read-only database:** DuckDB is opened with `read_only=True`, so writes fail in the engine itself.
- **No SQL from callers:** tools never accept SQL. Queries are fixed text with bound parameters, and ids are validated by a regex.
- **Least privilege:** columns are whitelisted, so no MSISDN, called numbers or wallet ids are returned. Rows are capped at 50.
- **MCP server:** `python -m leakguard.mcp --db data/leakguard.duckdb [--audit-dir data/agent]` is a minimal MCP-compatible JSON-RPC 2.0 server over stdio. It supports `initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`. It is built on the standard library because no new dependencies were approved. The official `mcp` Python SDK could replace `server.py` without changing the tools.
- **Same tools for the agent:** the agent calls the same `ReadOnlyTools` in-process.

## Audit log (`src/leakguard/audit/`)
- **Two copies:** the log is the `audit_log` table in `data/agent/agent.duckdb` plus `data/agent/audit.jsonl`.
- **What each entry holds:** seq, UTC timestamp, run id, finding id, actor, event, tool, input, SHA-256 of the output plus a 400-character preview, provider, model, the previous entry's hash, and its own hash.
- **Append-only:** the code has no update or delete path.
- **Tamper detection:** `verify()` recomputes the hash chain and checks that the table and the JSONL file agree, so an edited, deleted or reordered entry is detected.
- **Separate store:** agent state lives in its own DuckDB file, so the source data can stay read-only.
