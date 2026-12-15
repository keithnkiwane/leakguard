"""Naive threshold baseline: what a simple rules spreadsheet would do. No de-duplication awareness, no lag window,
no promotion table, no fuzzy bank matching, no per-wallet logic. Same output shape as the detectors."""
from leakguard.detectors.base import prepare

MISMATCH_PCT = 0.05          # flag a subscriber-day whose billed vs expected (or deducted vs billed) differs by > 5%
MAX_CALLS_PER_DAY = 30       # flag any SIM-day with > 30 voice calls (~10x a normal heavy user)
FLOAT_GAP_USD = 5.0          # flag any top-up whose bank deposit (by reference) is short by > 5 USD or missing
COMMISSION_SPIKE = 3.0       # flag an agent-day earning > 3x the agent's median daily commission (and > 2 USD)

USD = "CASE WHEN {t}.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END"

SQL = {
    "unbilled_usage": """SELECT p.mediation_file AS grp, p.cdr_id AS id, p.exp_usd AS loss
        FROM priced_cdr p WHERE NOT EXISTS (SELECT 1 FROM billing_records b WHERE b.cdr_id = p.cdr_id)""",
    "misrating": f"""WITH x AS (
          SELECT b.bill_id, p.sub_id, p.d, b.amount / {USD.format(t='b')} AS billed, p.qty * rp.rate_usd AS plan_usd
          FROM billing_records b JOIN priced_cdr p ON p.cdr_id = b.cdr_id JOIN exchange_rates fx ON fx.rate_date = p.d
          JOIN rate_plans rp ON rp.plan_id = p.plan_id AND rp.event_type = p.event_type),
        g AS (SELECT sub_id, d, sum(billed) AS b, sum(plan_usd) AS pl FROM x GROUP BY sub_id, d HAVING abs(b - pl) > {MISMATCH_PCT} * pl)
        SELECT x.sub_id AS grp, x.bill_id AS id, abs(x.billed - x.plan_usd) AS loss FROM x JOIN g USING (sub_id, d)""",
    "prepaid_mismatch": f"""WITH dd AS (
          SELECT x.deduction_id, x.sub_id, CAST(x.ts AS DATE) AS d, x.amount / {USD.format(t='x')} AS usd, x.cdr_id
          FROM prepaid_deductions x JOIN exchange_rates fx ON fx.rate_date = CAST(x.ts AS DATE)),
        bb AS (SELECT dd.sub_id, dd.d, sum(b.amount / {USD.format(t='b')}) AS billed
          FROM dd JOIN billing_records b ON b.cdr_id = dd.cdr_id JOIN exchange_rates fx ON fx.rate_date = dd.d GROUP BY 1, 2),
        g AS (SELECT dd.sub_id, dd.d, sum(dd.usd) AS ded, coalesce(any_value(bb.billed), 0) AS billed
          FROM dd LEFT JOIN bb USING (sub_id, d) GROUP BY 1, 2 HAVING abs(ded - billed) > {MISMATCH_PCT} * greatest(billed, 0.0001))
        SELECT dd.sub_id AS grp, dd.deduction_id AS id, abs(g.ded - g.billed) / count(*) OVER (PARTITION BY dd.sub_id, dd.d) AS loss
        FROM dd JOIN g USING (sub_id, d)""",
    "interconnect_bypass": f"""WITH g AS (SELECT sub_id, d FROM priced_cdr WHERE event_type = 'voice' GROUP BY 1, 2 HAVING count(*) > {MAX_CALLS_PER_DAY})
        SELECT p.sub_id AS grp, p.cdr_id AS id, p.duration_sec / 60.0 * 0.08 AS loss
        FROM priced_cdr p JOIN g USING (sub_id, d) WHERE p.event_type = 'voice'""",
    "float_mismatch": f"""WITH t AS (SELECT ref_id, float_delta_usd AS usd FROM agent_float_ledger WHERE entry_type = 'float_topup'),
        b AS (SELECT b.ref_id, sum(b.amount / {USD.format(t='b')}) AS usd FROM bank_ledger b
              JOIN exchange_rates fx ON fx.rate_date = b.value_date WHERE b.ref_id IS NOT NULL GROUP BY 1)
        SELECT t.ref_id AS grp, t.ref_id AS id, t.usd - coalesce(b.usd, 0) AS loss
        FROM t LEFT JOIN b USING (ref_id) WHERE t.usd - coalesce(b.usd, 0) > {FLOAT_GAP_USD}""",
    "commission_abuse": f"""WITH day AS (SELECT agent_id, d, sum(comm_usd) AS c FROM momo_ok WHERE agent_id IS NOT NULL GROUP BY 1, 2),
        med AS (SELECT agent_id, median(c) AS m FROM day GROUP BY 1),
        g AS (SELECT day.*, med.m FROM day JOIN med USING (agent_id) WHERE c > {COMMISSION_SPIKE} * m AND c > 2)
        SELECT m.agent_id AS grp, m.txn_id AS id, m.comm_usd * (1 - g.m / g.c) AS loss
        FROM momo_ok m JOIN g ON g.agent_id = m.agent_id AND g.d = m.d WHERE m.txn_type IN ('cash_in', 'cash_out')""",
}


def run_baseline(con) -> dict:
    prepare(con)
    out = {}
    for lt, sql in SQL.items():
        df = con.execute(sql).df()
        out[lt] = [{"leak_type": lt, "affected_ids": g["id"].tolist(), "estimated_loss_usd": float(g["loss"].sum())}
                   for _, g in df.groupby("grp", sort=True)]
    return out
