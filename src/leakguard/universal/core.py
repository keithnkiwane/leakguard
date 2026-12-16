"""Domain-agnostic core.

Canonical ledger chain (every pack maps its data onto these four tables, all money in USD):

  agreements  (agreement_id, counterparty, item, basis, rate)            what SHOULD be charged (contracts, tariffs, rates)
  events      (event_id, ts, counterparty, item, qty, value, source)     what HAPPENED (usage, activity, work, sales)
  charges     (charge_id, event_id, counterparty, item, ts, due_ts,      what WAS billed (invoices, fees, postings)
               amount, status, approved_by)
  settlements (settlement_id, charge_id, ts, amount)                     what WAS collected

Expected value of an event = qty * rate (basis per_unit), value * rate (pct_of_value) or value * (1 + rate) (cost_plus).

Six deterministic rule kinds compare stages of the chain. A pack picks kinds, items and thresholds; it never writes
new detection code unless it needs a new kind. Detection reads only these tables, never the ground truth."""
from dataclasses import dataclass, field

import duckdb

TABLES = {
    "agreements": ["agreement_id", "counterparty", "item", "basis", "rate"],
    "events": ["event_id", "ts", "counterparty", "item", "qty", "value", "source"],
    "charges": ["charge_id", "event_id", "counterparty", "item", "ts", "due_ts", "amount", "status", "approved_by"],
    "settlements": ["settlement_id", "charge_id", "ts", "amount"],
}

RULE_KINDS = {
    "unbilled": ("event", "An event happened but no charge exists after the grace period. Loss = expected value."),
    "rate_mismatch": ("charge", "Charge is lower than qty/value x agreed rate beyond tolerance. Loss = expected - charged."),
    "unapproved_waiver": ("charge", "Charge was waived or written off with no named approver. Loss = expected value."),
    "uncollected": ("charge", "Billed charge past due plus grace is not (fully) settled. Loss = amount - settled."),
    "share_underreport": ("event", "Self-reported revenue is below an independent measurement beyond tolerance. "
                                   "Loss = (measured - reported) x revenue-share rate."),
    "billing_lag": ("charge", "Charge raised more than max_days after the event. Loss = amount x cost of capital x "
                              "extra days / 365 (an assumption, stated in the rule)."),
}


@dataclass
class Rule:
    id: str
    name: str
    kind: str
    items: list
    params: dict = field(default_factory=dict)
    why: str = ""

    def describe(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind, "entity": RULE_KINDS[self.kind][0], "items": self.items,
                "params": self.params, "logic": RULE_KINDS[self.kind][1], "why_it_leaks": self.why}


EXPECTED_VIEW = """CREATE OR REPLACE TEMP VIEW expected AS
SELECT e.*, a.basis, a.rate,
       CASE a.basis WHEN 'per_unit' THEN e.qty * a.rate WHEN 'pct_of_value' THEN e.value * a.rate
                    WHEN 'cost_plus' THEN e.value * (1 + a.rate) END AS expected_amount
FROM events e JOIN agreements a ON a.counterparty = e.counterparty AND a.item = e.item"""


def _items(rule):
    return ", ".join("'" + i.replace("'", "") + "'" for i in rule.items)


def rule_sql(rule: Rule) -> str:
    """Return SQL with columns: id (affected record), counterparty, loss, plus context columns."""
    p, items = rule.params, _items(rule)
    if rule.kind == "unbilled":
        return f"""SELECT x.event_id AS id, x.counterparty, x.item, x.ts, x.expected_amount AS loss
FROM expected x
WHERE x.item IN ({items}) AND x.source = 'system'
  AND x.ts <= (SELECT max(ts) FROM events) - INTERVAL {int(p['grace_days'])} DAY
  AND NOT EXISTS (SELECT 1 FROM charges c WHERE c.event_id = x.event_id)
ORDER BY x.counterparty, x.event_id"""
    if rule.kind == "rate_mismatch":
        return f"""SELECT c.charge_id AS id, c.counterparty, c.item, c.ts, x.expected_amount AS expected, c.amount AS charged,
       x.expected_amount - c.amount AS loss
FROM charges c JOIN expected x ON x.event_id = c.event_id
WHERE c.item IN ({items}) AND c.status = 'billed'
  AND x.expected_amount - c.amount > greatest({p['tolerance_pct']} * x.expected_amount, {p['tolerance_abs']})
ORDER BY c.counterparty, c.charge_id"""
    if rule.kind == "unapproved_waiver":
        return f"""SELECT c.charge_id AS id, c.counterparty, c.item, c.ts, x.expected_amount AS loss
FROM charges c JOIN expected x ON x.event_id = c.event_id
WHERE c.item IN ({items}) AND c.status = 'waived' AND coalesce(trim(c.approved_by), '') = ''
ORDER BY c.counterparty, c.charge_id"""
    if rule.kind == "uncollected":
        return f"""WITH paid AS (SELECT charge_id, sum(amount) AS settled FROM settlements GROUP BY charge_id)
SELECT c.charge_id AS id, c.counterparty, c.item, c.due_ts AS ts, c.amount, coalesce(p.settled, 0) AS settled,
       c.amount - coalesce(p.settled, 0) AS loss
FROM charges c LEFT JOIN paid p ON p.charge_id = c.charge_id
WHERE c.item IN ({items}) AND c.status = 'billed'
  AND c.due_ts <= (SELECT max(ts) FROM events) - INTERVAL {int(p['grace_days'])} DAY
  AND c.amount - coalesce(p.settled, 0) > {p['tolerance_pct']} * c.amount
ORDER BY c.counterparty, c.charge_id"""
    if rule.kind == "share_underreport":
        return f"""SELECT r.event_id AS id, r.counterparty, r.item, r.ts, m.value AS measured, r.value AS reported, a.rate,
       (m.value - r.value) * a.rate AS loss
FROM events r
JOIN events m ON m.counterparty = r.counterparty AND m.item = r.item AND m.ts = r.ts AND m.source = 'measured'
JOIN agreements a ON a.counterparty = r.counterparty AND a.item = r.item
WHERE r.item IN ({items}) AND r.source = 'reported' AND m.value - r.value > {p['tolerance_pct']} * m.value
ORDER BY r.counterparty, r.event_id"""
    if rule.kind == "billing_lag":
        return f"""SELECT c.charge_id AS id, c.counterparty, c.item, c.ts, date_diff('day', e.ts, c.ts) AS days_to_bill, c.amount,
       c.amount * {p['annual_cost_of_capital']} * (date_diff('day', e.ts, c.ts) - {int(p['max_days'])}) / 365.0 AS loss
FROM charges c JOIN events e ON e.event_id = c.event_id
WHERE c.item IN ({items}) AND date_diff('day', e.ts, c.ts) > {int(p['max_days'])}
ORDER BY c.counterparty, c.charge_id"""
    raise ValueError(f"unknown rule kind {rule.kind}")


COLUMN_TYPES = {
    "agreements": {"agreement_id": "VARCHAR", "counterparty": "VARCHAR", "item": "VARCHAR", "basis": "VARCHAR", "rate": "DOUBLE"},
    "events": {"event_id": "VARCHAR", "ts": "DATE", "counterparty": "VARCHAR", "item": "VARCHAR", "qty": "DOUBLE", "value": "DOUBLE",
               "source": "VARCHAR"},
    "charges": {"charge_id": "VARCHAR", "event_id": "VARCHAR", "counterparty": "VARCHAR", "item": "VARCHAR", "ts": "DATE",
                "due_ts": "DATE", "amount": "DOUBLE", "status": "VARCHAR", "approved_by": "VARCHAR"},
    "settlements": {"settlement_id": "VARCHAR", "charge_id": "VARCHAR", "ts": "DATE", "amount": "DOUBLE"},
}


def _create_tables(con):
    for name, cols in COLUMN_TYPES.items():
        con.execute(f"CREATE TABLE {name} (" + ", ".join(f"{c} {t}" for c, t in cols.items()) + ")")


def connect(tables: dict) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB from pandas DataFrames (used by the synthetic generator path)."""
    con = duckdb.connect()
    _create_tables(con)
    for name, cols in TABLES.items():
        df = tables[name][cols]
        con.register(f"_{name}", df)
        con.execute(f"INSERT INTO {name} SELECT * FROM _{name}")
        con.unregister(f"_{name}")
    con.execute(EXPECTED_VIEW)
    return con


def connect_csv(paths: dict) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB from CSV files (no pandas). paths: table -> CSV path; settlements may be missing.
    Columns are matched by NAME and cast to the canonical types; extra columns are ignored."""
    con = duckdb.connect()
    _create_tables(con)
    for name, cols in COLUMN_TYPES.items():
        if name not in paths:
            continue
        src = "read_csv('" + str(paths[name]).replace("'", "''") + "', header = true, all_varchar = true)"
        sel = ", ".join((f"CAST(CAST(NULLIF(trim({c}), '') AS TIMESTAMP) AS DATE)" if t == "DATE" else f"CAST(NULLIF(trim({c}), '') AS {t})")
                        for c, t in cols.items())
        con.execute(f"INSERT INTO {name} SELECT {sel} FROM {src}")
    con.execute(EXPECTED_VIEW)
    return con


def _rows(con, sql):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _fmt(v):
    return round(v, 4) if isinstance(v, float) else (v.isoformat() if hasattr(v, "isoformat") else v)


def detect(con, rules: list, pack: str) -> list:
    """One finding per rule and counterparty. Deterministic: same tables -> same findings."""
    out = []
    for rule in rules:
        sql = rule_sql(rule)
        groups = {}
        for row in _rows(con, sql):
            groups.setdefault(row["counterparty"], []).append(row)
        for cp in sorted(groups, key=str):
            g = groups[cp]
            out.append({"id": f"{pack[:3].upper()}-{rule.id}-{len(out) + 1:04d}", "pack": pack, "rule_id": rule.id, "rule": rule.name,
                        "leak_type": rule.id, "counterparty": cp, "affected_ids": [r["id"] for r in g], "n_affected": len(g),
                        "estimated_loss_usd": round(float(sum(r["loss"] for r in g)), 2),
                        "evidence": {"sql": sql, "sample_rows": [{k: _fmt(v) for k, v in r.items()} for r in g[:5]]}})
    return out


def universe(con, rule: Rule) -> int:
    table = "events" if RULE_KINDS[rule.kind][0] == "event" else "charges"
    src = " AND source = 'reported'" if rule.kind == "share_underreport" else (" AND source = 'system'" if table == "events" else "")
    return con.execute(f"SELECT count(*) FROM {table} WHERE item IN ({_items(rule)}){src}").fetchall()[0][0]


def evaluate(con, rules: list, findings: list, gt_rows: list) -> dict:
    from .score import score
    return {r.id: score([g for g in gt_rows if g["rule_id"] == r.id], [f for f in findings if f["rule_id"] == r.id], universe(con, r))
            for r in rules}


def run_pack(pack) -> dict:
    """Generate the pack's labeled synthetic data, detect, and score against ground truth."""
    tables, gt = pack.generate()
    con = connect(tables)
    findings = detect(con, pack.RULES, pack.NAME)
    results = evaluate(con, pack.RULES, findings, gt.to_dict("records"))
    con.close()
    return {"tables": tables, "ground_truth": gt, "findings": findings, "results": results}
