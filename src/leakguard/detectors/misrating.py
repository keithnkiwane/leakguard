"""Detector 2 - misrating.
Rule: the rate applied on a billing record must equal the subscriber's plan rate (minus any promotion active on the event date).
Differences above the tolerance are misrated; they are grouped per subscriber."""
from .base import Finding, Params, number, query, sample_rows

LEAK = "misrating"


def detect(con, p: Params) -> list:
    sql = f"""SELECT b.bill_id, p.sub_id, p.d, p.plan_id AS plan_expected, b.plan_id_applied, b.billed_qty,
       b.rate_applied_usd, p.exp_rate_usd,
       b.billed_qty * (p.exp_rate_usd - b.rate_applied_usd) AS delta_usd   -- positive = under-rated (revenue lost)
FROM billing_records b JOIN priced_cdr p ON p.cdr_id = b.cdr_id
WHERE abs(b.rate_applied_usd - p.exp_rate_usd) > {p.rate_tolerance} * p.exp_rate_usd
ORDER BY p.sub_id, b.bill_id"""
    df = query(con, sql)
    out = []
    for sub, g in df.groupby("sub_id", sort=True):
        n = len(g)
        under = g["delta_usd"].sum() > 0
        out.append(Finding("", LEAK, g["bill_id"].tolist(), g["delta_usd"].abs().sum(), round(min(0.99, 0.8 + 0.02 * n), 2), {
            "queries": [sql], "sample_rows": sample_rows(g),
            "summary": {"sub_id": sub, "records": n, "plan_expected": g["plan_expected"].iloc[0],
                        "plan_applied": sorted(g["plan_id_applied"].unique().tolist()),
                        "direction": "under-rated (revenue lost)" if under else "over-rated (customer overcharged)",
                        "first_day": str(g["d"].min())[:10], "last_day": str(g["d"].max())[:10]},
        }))
    return number("M", out)
