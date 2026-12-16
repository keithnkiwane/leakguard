"""Domain-agnostic core.

Canonical ledger chain (every pack maps its data onto these four tables, all money in USD):

  agreements  (agreement_id, counterparty, item, basis, rate)            what SHOULD be charged (contracts, tariffs, rates)
  events      (event_id, ts, counterparty, item, qty, value, source)     what HAPPENED (usage, activity, work, sales)
  charges     (charge_id, event_id, counterparty, item, ts, due_ts,      what WAS billed (invoices, fees, postings)
               amount, status, approved_by, approved_at, beneficiary)
  settlements (settlement_id, charge_id, ts, amount)                     what WAS collected
  approvers   (approver_id)                                              optional: who may approve a waiver

charges.approved_at and charges.beneficiary and the approvers table are OPTIONAL (added in Stage 2); files without
them keep working.

Expected value of an event = qty * rate (basis per_unit), value * rate (pct_of_value) or value * (1 + rate) (cost_plus).

Rule kinds compare stages of the chain. A pack picks kinds, items and thresholds; it never writes new detection code
unless it needs a new kind. Detection reads only these tables, never the ground truth.

Charge statuses: billed | waived | disputed | void | reversed | cancelled.
  - void, reversed, cancelled charges do NOT count as billed (the event is unbilled).
  - disputed charges are excluded from 'uncollected' and reported separately.
Dates are compared with an explicit as_of date (the review date), never with "today"."""
import datetime as _dt
from dataclasses import dataclass, field, replace

import duckdb

TABLES = {
    "agreements": ["agreement_id", "counterparty", "item", "basis", "rate"],
    "events": ["event_id", "ts", "counterparty", "item", "qty", "value", "source"],
    "charges": ["charge_id", "event_id", "counterparty", "item", "ts", "due_ts", "amount", "status", "approved_by"],
    "settlements": ["settlement_id", "charge_id", "ts", "amount"],
}
OPTIONAL_CHARGE_COLUMNS = {"approved_at": "DATE", "beneficiary": "VARCHAR"}
NOT_BILLED_STATUSES = ("void", "reversed", "cancelled")
STATUSES = ("billed", "waived", "disputed", *NOT_BILLED_STATUSES)

RULE_KINDS = {
    "unbilled": ("event", "An event happened but no valid charge exists after the grace period (void, reversed and "
                          "cancelled charges do not count as billed). Loss = expected value."),
    "rate_mismatch": ("charge", "Charge is lower than qty/value x agreed rate beyond tolerance. Loss = expected - charged."),
    "overbilling": ("charge", "Charge is HIGHER than qty/value x agreed rate beyond tolerance. Overbilling risk for the "
                              "customer; reported separately and never counted as recoverable leakage."),
    "unapproved_waiver": ("charge", "Charge was waived or written off without a valid approval: no approver, approver not "
                                    "in the approvers list (if given), approval dated before the usage, or approver is the "
                                    "beneficiary. Loss = expected value."),
    "uncollected": ("charge", "Billed charge past due plus grace is not (fully) settled. Disputed charges are excluded "
                              "and reported separately. Loss = amount - settled."),
    "share_underreport": ("event", "Self-reported revenue is below an independent measurement beyond tolerance. "
                                   "Loss = (measured - reported) x revenue-share rate."),
    "billing_lag": ("charge", "Charge raised more than max_days after the event. Loss = amount x cost of capital x "
                              "extra days / 365 (an assumption, stated in the rule)."),
}
RECOVERY_EXCLUDED_KINDS = {"overbilling"}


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
                "params": self.params, "logic": RULE_KINDS[self.kind][1], "why_it_leaks": self.why,
                "counts_as_recovery": self.kind not in RECOVERY_EXCLUDED_KINDS}


def with_overbilling(rules: list) -> list:
    """Every rate_mismatch rule gets a paired overbilling rule (same items and tolerances), id '<id>-OVER'."""
    out = []
    for r in rules:
        out.append(r)
        if r.kind == "rate_mismatch":
            out.append(replace(r, id=r.id + "-OVER", name=r.name + " (overbilling risk)", kind="overbilling", params=dict(r.params),
                               why="Charged above the agreed rate: a customer-overbilling / refund risk, not money to recover."))
    return out


EXPECTED_VIEW = """CREATE OR REPLACE TEMP VIEW expected AS
SELECT e.*, a.basis, a.rate,
       CASE a.basis WHEN 'per_unit' THEN e.qty * a.rate WHEN 'pct_of_value' THEN e.value * a.rate
                    WHEN 'cost_plus' THEN e.value * (1 + a.rate) END AS expected_amount
FROM events e JOIN agreements a ON a.counterparty = e.counterparty AND a.item = e.item"""


def _items(rule):
    return ", ".join("'" + i.replace("'", "") + "'" for i in rule.items)


def _as_of(as_of) -> str:
    if isinstance(as_of, (_dt.date, _dt.datetime)):
        as_of = as_of.isoformat()[:10]
    return f"DATE '{_dt.date.fromisoformat(str(as_of)[:10]).isoformat()}'"


def resolve_as_of(con, as_of=None) -> str:
    """Explicit as_of if given, else the latest date in events, charges or settlements (documented fallback)."""
    if as_of:
        return _dt.date.fromisoformat(str(as_of)[:10]).isoformat()
    v = con.execute("SELECT greatest((SELECT max(ts) FROM events), (SELECT max(ts) FROM charges), (SELECT max(ts) FROM settlements))").fetchall()[0][0]
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def rule_sql(rule: Rule, as_of: str) -> str:
    """Return SQL with columns: id (affected record), counterparty, loss, plus context columns."""
    p, items, A = rule.params, _items(rule), _as_of(as_of)
    not_billed = ", ".join(f"'{s}'" for s in NOT_BILLED_STATUSES)
    tol = f"greatest({{pct}} * {{base}}, {{abs_}})"
    if rule.kind == "unbilled":
        return f"""SELECT x.event_id AS id, x.counterparty, x.item, x.ts, x.expected_amount AS loss
FROM expected x
WHERE x.item IN ({items}) AND x.source = 'system'
  AND x.ts <= {A} - INTERVAL {int(p['grace_days'])} DAY
  AND NOT EXISTS (SELECT 1 FROM charges c WHERE c.event_id = x.event_id AND lower(coalesce(c.status, '')) NOT IN ({not_billed}))
ORDER BY x.counterparty, x.event_id"""
    if rule.kind in ("rate_mismatch", "overbilling"):
        diff = "x.expected_amount - c.amount" if rule.kind == "rate_mismatch" else "c.amount - x.expected_amount"
        t = tol.format(pct=p["tolerance_pct"], base="x.expected_amount", abs_=p["tolerance_abs"])
        return f"""SELECT c.charge_id AS id, c.counterparty, c.item, c.ts, x.expected_amount AS expected, c.amount AS charged,
       {diff} AS loss
FROM charges c JOIN expected x ON x.event_id = c.event_id
WHERE c.item IN ({items}) AND lower(c.status) IN ('billed', 'disputed')
  AND {diff} > {t}
ORDER BY c.counterparty, c.charge_id"""
    if rule.kind == "unapproved_waiver":
        return f"""SELECT c.charge_id AS id, c.counterparty, c.item, c.ts, x.ts AS usage_ts, c.approved_by, c.approved_at,
       coalesce(nullif(trim(c.beneficiary), ''), c.counterparty) AS beneficiary,
       CASE WHEN coalesce(trim(c.approved_by), '') = '' THEN 'no approver'
            WHEN (SELECT count(*) FROM approvers) > 0
                 AND NOT EXISTS (SELECT 1 FROM approvers a WHERE lower(trim(a.approver_id)) = lower(trim(c.approved_by))) THEN 'approver not in approvers list'
            WHEN c.approved_at IS NOT NULL AND c.approved_at < x.ts THEN 'approval dated before usage'
            WHEN lower(trim(c.approved_by)) = lower(trim(coalesce(nullif(trim(c.beneficiary), ''), c.counterparty))) THEN 'approver is the beneficiary'
       END AS reason,
       x.expected_amount AS loss
FROM charges c JOIN expected x ON x.event_id = c.event_id
WHERE c.item IN ({items}) AND lower(c.status) = 'waived'
  AND (coalesce(trim(c.approved_by), '') = ''
       OR ((SELECT count(*) FROM approvers) > 0
           AND NOT EXISTS (SELECT 1 FROM approvers a WHERE lower(trim(a.approver_id)) = lower(trim(c.approved_by))))
       OR (c.approved_at IS NOT NULL AND c.approved_at < x.ts)
       OR lower(trim(c.approved_by)) = lower(trim(coalesce(nullif(trim(c.beneficiary), ''), c.counterparty))))
ORDER BY c.counterparty, c.charge_id"""
    if rule.kind == "uncollected":
        return f"""WITH paid AS (SELECT charge_id, sum(amount) AS settled FROM settlements GROUP BY charge_id)
SELECT c.charge_id AS id, c.counterparty, c.item, c.due_ts AS ts, c.amount, coalesce(p.settled, 0) AS settled,
       c.amount - coalesce(p.settled, 0) AS loss
FROM charges c LEFT JOIN paid p ON p.charge_id = c.charge_id
WHERE c.item IN ({items}) AND lower(c.status) = 'billed'
  AND c.due_ts <= {A} - INTERVAL {int(p['grace_days'])} DAY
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
WHERE c.item IN ({items}) AND lower(coalesce(c.status, '')) NOT IN ({not_billed}) AND c.ts <= {A}
  AND date_diff('day', e.ts, c.ts) > {int(p['max_days'])}
ORDER BY c.counterparty, c.charge_id"""
    raise ValueError(f"unknown rule kind {rule.kind}")


def disputed_sql(rule: Rule, as_of: str) -> str:
    """Disputed charges that would otherwise be 'uncollected' candidates (past due plus grace, not fully settled)."""
    p, items, A = rule.params, _items(rule), _as_of(as_of)
    return f"""WITH paid AS (SELECT charge_id, sum(amount) AS settled FROM settlements GROUP BY charge_id)
SELECT c.charge_id AS id, c.counterparty, c.item, c.due_ts AS ts, c.amount, coalesce(p.settled, 0) AS settled,
       c.amount - coalesce(p.settled, 0) AS open_amount
FROM charges c LEFT JOIN paid p ON p.charge_id = c.charge_id
WHERE c.item IN ({items}) AND lower(c.status) = 'disputed'
  AND c.due_ts <= {A} - INTERVAL {int(p['grace_days'])} DAY
  AND c.amount - coalesce(p.settled, 0) > {p['tolerance_pct']} * c.amount
ORDER BY c.counterparty, c.charge_id"""


COLUMN_TYPES = {
    "agreements": {"agreement_id": "VARCHAR", "counterparty": "VARCHAR", "item": "VARCHAR", "basis": "VARCHAR", "rate": "DOUBLE"},
    "events": {"event_id": "VARCHAR", "ts": "DATE", "counterparty": "VARCHAR", "item": "VARCHAR", "qty": "DOUBLE", "value": "DOUBLE",
               "source": "VARCHAR"},
    "charges": {"charge_id": "VARCHAR", "event_id": "VARCHAR", "counterparty": "VARCHAR", "item": "VARCHAR", "ts": "DATE",
                "due_ts": "DATE", "amount": "DOUBLE", "status": "VARCHAR", "approved_by": "VARCHAR"},
    "settlements": {"settlement_id": "VARCHAR", "charge_id": "VARCHAR", "ts": "DATE", "amount": "DOUBLE"},
    "approvers": {"approver_id": "VARCHAR"},
}


def _create_tables(con):
    for name, cols in COLUMN_TYPES.items():
        extra = OPTIONAL_CHARGE_COLUMNS if name == "charges" else {}
        con.execute(f"CREATE TABLE {name} (" + ", ".join(f"{c} {t}" for c, t in {**cols, **extra}.items()) + ")")


def connect(tables: dict) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB from pandas DataFrames (used by the synthetic generator path)."""
    con = duckdb.connect()
    _create_tables(con)
    for name, cols in TABLES.items():
        if name not in tables:
            continue
        df = tables[name]
        use = [c for c in list(cols) + list(OPTIONAL_CHARGE_COLUMNS if name == "charges" else {}) if c in df.columns]
        con.register(f"_{name}", df[use])
        con.execute(f"INSERT INTO {name} ({', '.join(use)}) SELECT * FROM _{name}")
        con.unregister(f"_{name}")
    if "approvers" in tables:
        con.register("_approvers", tables["approvers"][["approver_id"]])
        con.execute("INSERT INTO approvers SELECT * FROM _approvers")
    con.execute(EXPECTED_VIEW)
    return con


def _csv_columns(con, path) -> list:
    src = "read_csv('" + str(path).replace("'", "''") + "', header = true, all_varchar = true)"
    return [r[0].strip().lower() for r in con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]


def connect_csv(paths: dict) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB from CSV files (no pandas). paths: table -> CSV path; settlements and approvers may be missing.
    Columns are matched by NAME and cast to the canonical types; extra columns are ignored. Optional charges columns
    (approved_at, beneficiary) are loaded when present."""
    con = duckdb.connect()
    _create_tables(con)
    for name, cols in COLUMN_TYPES.items():
        if name not in paths:
            continue
        src = "read_csv('" + str(paths[name]).replace("'", "''") + "', header = true, all_varchar = true)"
        types = dict(cols)
        if name == "charges":
            present = set(_csv_columns(con, paths[name]))
            types.update({c: t for c, t in OPTIONAL_CHARGE_COLUMNS.items() if c in present})
        sel = ", ".join((f"CAST(CAST(NULLIF(trim({c}), '') AS TIMESTAMP) AS DATE)" if t == "DATE" else f"CAST(NULLIF(trim({c}), '') AS {t})")
                        for c, t in types.items())
        con.execute(f"INSERT INTO {name} ({', '.join(types)}) SELECT {sel} FROM {src}")
    con.execute("UPDATE charges SET status = lower(trim(status))")
    con.execute(EXPECTED_VIEW)
    return con


def _rows(con, sql):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _fmt(v):
    return round(v, 4) if isinstance(v, float) else (v.isoformat() if hasattr(v, "isoformat") else v)


def detect(con, rules: list, pack: str, as_of=None) -> list:
    """One finding per rule and counterparty. Deterministic: same tables + same as_of -> same findings.
    rules should already include the paired overbilling rules (see with_overbilling)."""
    as_of = resolve_as_of(con, as_of)
    out = []
    for rule in rules:
        sql = rule_sql(rule, as_of)
        groups = {}
        for row in _rows(con, sql):
            groups.setdefault(row["counterparty"], []).append(row)
        for cp in sorted(groups, key=str):
            g = groups[cp]
            out.append({"id": f"{pack[:3].upper()}-{rule.id}-{len(out) + 1:04d}", "pack": pack, "rule_id": rule.id, "rule": rule.name,
                        "leak_type": rule.id, "kind": rule.kind, "category": "overbilling_risk" if rule.kind == "overbilling" else "recoverable",
                        "counterparty": cp, "affected_ids": [r["id"] for r in g], "n_affected": len(g),
                        "estimated_loss_usd": round(float(sum(r["loss"] for r in g)), 2),
                        "evidence": {"sql": sql, "sample_rows": [{k: _fmt(v) for k, v in r.items()} for r in g[:5]]}})
    return out


def disputed_report(con, rules: list, as_of=None) -> dict:
    """Disputed charges excluded from the uncollected rules, reported separately."""
    as_of = resolve_as_of(con, as_of)
    seen, rows = set(), []
    for rule in rules:
        if rule.kind != "uncollected":
            continue
        for r in _rows(con, disputed_sql(rule, as_of)):
            if r["id"] not in seen:
                seen.add(r["id"])
                rows.append(r)
    return {"count": len(rows), "open_amount_usd": round(sum(float(r["open_amount"]) for r in rows), 2),
            "note": "Disputed charges are excluded from 'uncollected' findings and listed here for separate handling.",
            "items": [{k: _fmt(v) for k, v in r.items()} for r in rows[:50]]}


def universe(con, rule: Rule) -> int:
    table = "events" if RULE_KINDS[rule.kind][0] == "event" else "charges"
    src = " AND source = 'reported'" if rule.kind == "share_underreport" else (" AND source = 'system'" if table == "events" else "")
    return con.execute(f"SELECT count(*) FROM {table} WHERE item IN ({_items(rule)}){src}").fetchall()[0][0]


def evaluate(con, rules: list, findings: list, gt_rows: list) -> dict:
    from .score import score
    return {r.id: score([g for g in gt_rows if g["rule_id"] == r.id], [f for f in findings if f["rule_id"] == r.id], universe(con, r))
            for r in rules}


def run_pack(pack) -> dict:
    """Generate the pack's labeled synthetic data, detect (with the pack's fixed as_of), and score against ground truth."""
    tables, gt = pack.generate()
    con = connect(tables)
    rules = with_overbilling(pack.RULES)
    as_of = getattr(pack, "AS_OF", None)
    findings = detect(con, rules, pack.NAME, as_of)
    results = evaluate(con, rules, findings, gt.to_dict("records"))
    disputed = disputed_report(con, rules, as_of)
    con.close()
    return {"tables": tables, "ground_truth": gt, "findings": findings, "results": results, "disputed": disputed,
            "as_of": resolve_as_of(connect(tables), as_of)}
