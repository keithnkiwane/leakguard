"""Detector 3 - prepaid deduction mismatch.
Rule: for the same CDR, the balance deduction must equal the billed amount. Both are converted to USD with the
exchange-rate table (billing.fx_rate can be null). Mismatches beyond the tolerance are grouped per subscriber."""
from .base import Finding, Params, number, query, sample_rows

LEAK = "prepaid_mismatch"


def detect(con, p: Params) -> list:
    sql = f"""SELECT * FROM (
  SELECT d.deduction_id, d.sub_id, p.d,
         d.amount / CASE WHEN d.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS deducted_usd,
         b.amount / CASE WHEN b.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS billed_usd
  FROM prepaid_deductions d
  JOIN billing_records b ON b.cdr_id = d.cdr_id
  JOIN priced_cdr p ON p.cdr_id = d.cdr_id
  JOIN exchange_rates fx ON fx.rate_date = p.d)
WHERE billed_usd > 0 AND abs(deducted_usd / billed_usd - 1) > {p.deduction_tolerance}
ORDER BY sub_id, deduction_id"""
    df = query(con, sql)
    df["gap_usd"] = df["billed_usd"] - df["deducted_usd"]       # positive = customer under-charged
    out = []
    for sub, g in df.groupby("sub_id", sort=True):
        n = len(g)
        ratio = float((g["deducted_usd"] / g["billed_usd"]).median())
        out.append(Finding("", LEAK, g["deduction_id"].tolist(), g["gap_usd"].abs().sum(), round(min(0.99, 0.8 + 0.02 * n), 2), {
            "queries": [sql], "sample_rows": sample_rows(g),
            "summary": {"sub_id": sub, "records": n, "median_deducted_over_billed": round(ratio, 3),
                        "direction": "under-deduction (revenue lost)" if g["gap_usd"].sum() > 0 else "over-deduction (customer overcharged)",
                        "first_day": str(g["d"].min())[:10], "last_day": str(g["d"].max())[:10]},
        }))
    return number("P", out)
