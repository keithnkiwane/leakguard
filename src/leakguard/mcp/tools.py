"""Read-only, least-privilege evidence tools. Used in-process by the agent and over stdio by the MCP server.

- The database is opened with read_only=True, so any write fails at the engine level.
- Tools never accept SQL. Every query is fixed text with bound parameters.
- Only whitelisted tables/columns are returned (no MSISDN or wallet ids), and rows are capped."""
import json
import re

import duckdb

MAX_ROWS = 50
ID_RE = re.compile(r"^[A-Za-z0-9_\-.:]{1,64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# leak type -> (table, id column, whitelisted columns) for get_evidence_rows
EVIDENCE = {
    "unbilled_usage": ("cdrs", "cdr_id", "cdr_id, sub_id, event_type, start_ts, duration_sec, data_mb, switch_id, mediation_file, ingested_ts"),
    "interconnect_bypass": ("cdrs", "cdr_id", "cdr_id, sub_id, event_type, start_ts, duration_sec, switch_id"),
    "misrating": ("billing_records", "bill_id", "bill_id, cdr_id, sub_id, plan_id_applied, billed_qty, rate_applied_usd, amount, currency, rated_ts"),
    "prepaid_mismatch": ("prepaid_deductions", "deduction_id", "deduction_id, sub_id, cdr_id, ts, amount, currency, balance_bucket"),
    "float_mismatch": ("agent_float_ledger", "ref_id", "entry_id, agent_id, ts, entry_type, ref_id, float_delta_usd"),
    "commission_abuse": ("momo_transactions", "txn_id", "txn_id, ts, txn_type, agent_id, amount, currency, agent_commission, status"),
}

SCHEMAS = {
    "get_finding": ("A detector finding: type, estimated loss, confidence, summary, first affected ids.", {"finding_id": "string"}),
    "get_evidence_rows": ("Source rows for a finding's affected records (whitelisted columns, max 50).", {"finding_id": "string", "limit": "integer"}),
    "get_subscriber_summary": ("Subscriber plan/type/currency/region and usage counts (no MSISDN or wallet).", {"sub_id": "string"}),
    "get_rate_plan": ("Rates per event type for a plan, and its promotions.", {"plan_id": "string"}),
    "get_recon_day": ("Daily reconciliation row (records and USD per stage) for a date YYYY-MM-DD.", {"day": "string"}),
    "get_agent_summary": ("Mobile money agent: region, settlement currency, txn counts and commission.", {"agent_id": "string"}),
}


class ToolError(ValueError):
    pass


def _id(v, name):
    if not isinstance(v, str) or not ID_RE.match(v):
        raise ToolError(f"invalid {name}")
    return v


def _rows(df):
    return json.loads(df.to_json(orient="records", date_format="iso"))


class ReadOnlyTools:
    def __init__(self, db_path: str):
        self.con = duckdb.connect(str(db_path), read_only=True)

    def list(self) -> list:
        out = []
        for name, (desc, params) in SCHEMAS.items():
            props = {k: {"type": t} for k, t in params.items()}
            req = [k for k in params if k != "limit"]
            out.append({"name": name, "description": desc, "inputSchema": {"type": "object", "properties": props, "required": req,
                                                                           "additionalProperties": False}})
        return out

    def call(self, name: str, args: dict | None) -> dict:
        if name not in SCHEMAS:
            raise ToolError(f"unknown tool {name!r}")
        args = args or {}
        extra = set(args) - set(SCHEMAS[name][1])
        if extra:
            raise ToolError(f"unexpected arguments {sorted(extra)}")
        return getattr(self, name)(**args)

    def _q(self, sql: str, params: list):
        return self.con.execute(sql, params).df()

    def _finding(self, finding_id):
        df = self._q("SELECT id, leak_type, estimated_loss_usd, confidence, n_affected, affected_ids, evidence FROM findings WHERE id = ?",
                     [_id(finding_id, "finding_id")])
        if df.empty:
            raise ToolError(f"finding {finding_id} not found")
        return df.iloc[0]

    def get_finding(self, finding_id: str) -> dict:
        r = self._finding(finding_id)
        ev = json.loads(r["evidence"])
        return {"id": r["id"], "leak_type": r["leak_type"], "estimated_loss_usd": round(float(r["estimated_loss_usd"]), 4),
                "confidence": float(r["confidence"]), "n_affected": int(r["n_affected"]), "summary": ev.get("summary", {}),
                "first_affected_ids": list(r["affected_ids"])[:10], "detector_queries": len(ev.get("queries", []))}

    def get_evidence_rows(self, finding_id: str, limit: int = 10) -> dict:
        if not isinstance(limit, int) or limit < 1:
            raise ToolError("limit must be a positive integer")
        r = self._finding(finding_id)
        table, key, cols = EVIDENCE[r["leak_type"]]
        ids = list(r["affected_ids"])[: min(limit, MAX_ROWS)]
        rows = self._q(f"SELECT DISTINCT {cols} FROM {table} WHERE {key} IN (SELECT unnest(?)) ORDER BY {key} LIMIT {MAX_ROWS}", [ids])
        out = {"table": table, "rows": _rows(rows)}
        if r["leak_type"] == "float_mismatch":
            out["bank_rows"] = _rows(self._q("SELECT bank_txn_id, value_date, ref_id, agent_id, amount, currency FROM bank_ledger "
                                             f"WHERE ref_id IN (SELECT unnest(?)) LIMIT {MAX_ROWS}", [ids]))
        return out

    def get_subscriber_summary(self, sub_id: str) -> dict:
        s = self._q("SELECT sub_id, plan_id, sub_type, currency, region, activation_date FROM subscribers WHERE sub_id = ?", [_id(sub_id, "sub_id")])
        if s.empty:
            raise ToolError(f"subscriber {sub_id} not found")
        u = self._q("SELECT event_type, count(DISTINCT cdr_id) AS cdrs FROM cdrs WHERE sub_id = ? GROUP BY 1 ORDER BY 1", [sub_id])
        return {"subscriber": _rows(s)[0], "usage": _rows(u)}

    def get_rate_plan(self, plan_id: str) -> dict:
        rates = self._q("SELECT plan_id, plan_name, sub_type, event_type, unit, rate_usd FROM rate_plans WHERE plan_id = ? ORDER BY event_type",
                        [_id(plan_id, "plan_id")])
        if rates.empty:
            raise ToolError(f"plan {plan_id} not found")
        promos = self._q("SELECT promo_id, event_type, start_date, end_date, discount FROM promotions WHERE plan_id = ?", [plan_id])
        return {"rates": _rows(rates), "promotions": _rows(promos)}

    def get_recon_day(self, day: str) -> dict:
        if not isinstance(day, str) or not DATE_RE.match(day):
            raise ToolError("day must be YYYY-MM-DD")
        df = self._q("SELECT * FROM recon_gaps WHERE CAST(day AS DATE) = CAST(? AS DATE)", [day])
        return {"day": day, "row": _rows(df)[0] if len(df) else None}

    def get_agent_summary(self, agent_id: str) -> dict:
        a = self._q("SELECT agent_id, region, settlement_currency FROM agents WHERE agent_id = ?", [_id(agent_id, "agent_id")])
        if a.empty:
            raise ToolError(f"agent {agent_id} not found")
        t = self._q("SELECT txn_type, count(DISTINCT txn_id) AS txns, sum(agent_commission) AS commission_local FROM momo_transactions "
                    "WHERE agent_id = ? AND status = 'completed' GROUP BY 1 ORDER BY 1", [agent_id])
        return {"agent": _rows(a)[0], "activity": _rows(t)}
