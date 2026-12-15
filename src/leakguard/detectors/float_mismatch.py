"""Detector 5 - mobile money float mismatch.
Rule: every float top-up credited in the e-money ledger must have a bank deposit of the same value (USD-normalised).
Match by reference; if the bank narrative is missing, match by agent + value date (same day or T+1) + amount within tolerance.
Short or missing deposits are findings. Top-ups inside the lag window are still settling and are ignored."""
from .base import Finding, Params, number, query, sample_rows

LEAK = "float_mismatch"


def detect(con, p: Params) -> list:
    sql = f"""WITH topups AS (
  SELECT ref_id, agent_id, ts, CAST(ts AS DATE) AS d, float_delta_usd AS ledger_usd
  FROM agent_float_ledger
  WHERE entry_type = 'float_topup'
    AND ts <= (SELECT max(ts) FROM agent_float_ledger) - INTERVAL {p.float_lag_days} DAY),
bank AS (
  SELECT b.ref_id, b.agent_id, b.value_date,
         b.amount / CASE WHEN b.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS bank_usd
  FROM bank_ledger b JOIN exchange_rates fx ON fx.rate_date = b.value_date),
by_ref AS (SELECT t.ref_id, sum(b.bank_usd) AS bank_usd FROM topups t JOIN bank b ON b.ref_id = t.ref_id GROUP BY 1),
by_amount AS (   -- bank narrative lost: same agent, value date d or d+1, amount within tolerance
  SELECT t.ref_id, max(b.bank_usd) AS bank_usd
  FROM topups t JOIN bank b ON b.ref_id IS NULL AND b.agent_id = t.agent_id AND b.value_date BETWEEN t.d AND t.d + INTERVAL 1 DAY
       AND abs(b.bank_usd / t.ledger_usd - 1) <= {p.float_tolerance}
  WHERE t.ref_id NOT IN (SELECT ref_id FROM by_ref) GROUP BY 1)
SELECT t.ref_id, t.agent_id, t.d, t.ledger_usd,
       coalesce(r.bank_usd, a.bank_usd, 0) AS bank_usd,
       t.ledger_usd - coalesce(r.bank_usd, a.bank_usd, 0) AS gap_usd
FROM topups t LEFT JOIN by_ref r ON r.ref_id = t.ref_id LEFT JOIN by_amount a ON a.ref_id = t.ref_id
WHERE t.ledger_usd - coalesce(r.bank_usd, a.bank_usd, 0) > {p.float_tolerance} * t.ledger_usd
ORDER BY t.ref_id"""
    df = query(con, sql)
    out = []
    for _, r in df.iterrows():
        missing = r["bank_usd"] == 0
        out.append(Finding("", LEAK, [r["ref_id"]], r["gap_usd"], 0.95 if missing else 0.9, {
            "queries": [sql], "sample_rows": sample_rows(df[df["ref_id"] == r["ref_id"]]),
            "summary": {"agent_id": r["agent_id"], "ledger_usd": round(r["ledger_usd"], 2), "bank_usd": round(r["bank_usd"], 2),
                        "kind": "no bank deposit found" if missing else "bank received less than the ledger credited"},
        }))
    return number("F", out)
