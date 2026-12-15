"""Daily reconciliation. Counts and USD totals per day at each stage.

Stages (all keyed on the CDR event date except payments, which are keyed on payment date):
  mediation  de-duplicated CDRs, valued at the customer's plan rate (what usage SHOULD earn)
  rating     billing_records (rated usage), LRD normalised to USD with exchange_rates
  billing    charge actually posted: prepaid balance deductions + postpaid billing records
  payment    payments received that day (not 1:1 with usage, so it is shown as collections, not as a loss)
Days inside the lag window are marked pending: their gaps are mostly records still in flight, not leaks."""
import pandas as pd

from ..detectors.base import Params, prepare

STAGE_SQL = """
CREATE OR REPLACE TEMP VIEW recon_stage AS
SELECT d AS day, 'mediation' AS stage, count(*) AS records, sum(exp_usd) AS usd FROM priced_cdr GROUP BY d
UNION ALL
SELECT p.d, 'rating', count(*), sum(b.amount / CASE WHEN b.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END)
FROM billing_records b JOIN priced_cdr p ON p.cdr_id = b.cdr_id JOIN exchange_rates fx ON fx.rate_date = p.d GROUP BY p.d
UNION ALL
SELECT d, 'billing', count(*), sum(usd) FROM (
  SELECT p.d, x.amount / CASE WHEN x.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS usd
  FROM prepaid_deductions x JOIN priced_cdr p ON p.cdr_id = x.cdr_id JOIN exchange_rates fx ON fx.rate_date = p.d
  UNION ALL
  SELECT p.d, b.amount / CASE WHEN b.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END
  FROM billing_records b JOIN priced_cdr p ON p.cdr_id = b.cdr_id JOIN exchange_rates fx ON fx.rate_date = p.d
  WHERE p.sub_type = 'postpaid') GROUP BY d
UNION ALL
SELECT day, 'payment', count(*), sum(usd) FROM (
  SELECT CAST(pay.ts AS DATE) AS day, pay.amount / CASE WHEN pay.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS usd
  FROM (SELECT DISTINCT ON (payment_id) * FROM payments) pay JOIN exchange_rates fx ON fx.rate_date = CAST(pay.ts AS DATE)) GROUP BY day
"""


def run_recon(con, params: Params | None = None) -> tuple:
    """Returns (recon_daily long table, recon_gaps wide table) and writes both to the database."""
    p = params or Params()
    prepare(con)
    con.execute(STAGE_SQL)
    as_of = con.execute("SELECT CAST(ts AS DATE) FROM as_of").fetchone()[0]
    daily = con.execute("SELECT * FROM recon_stage ORDER BY day, stage").df()
    daily["pending"] = daily["day"] > pd.Timestamp(as_of) - pd.Timedelta(days=p.lag_days)
    w = daily.pivot(index="day", columns="stage", values=["records", "usd"])
    w.columns = [f"{b}_{a}" for a, b in w.columns]
    g = w.reset_index().fillna(0)
    for stage in ("mediation", "rating", "billing", "payment"):     # a stage with no rows still gets zero columns
        for kind in ("records", "usd"):
            if f"{stage}_{kind}" not in g:
                g[f"{stage}_{kind}"] = 0
    g["lost_records_mediation_to_rating"] = g["mediation_records"] - g["rating_records"]
    g["gap_usd_mediation_to_rating"] = g["mediation_usd"] - g["rating_usd"]     # unbilled + net misrating
    g["gap_usd_rating_to_billing"] = g["rating_usd"] - g["billing_usd"]        # net deduction mismatch (+ unbilled prepaid)
    g["pending"] = g["day"] > pd.Timestamp(as_of) - pd.Timedelta(days=p.lag_days)
    num = g.select_dtypes("number").columns
    g[num] = g[num].round(4)
    for name, df in (("recon_daily", daily), ("recon_gaps", g)):
        con.register("_df", df)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _df")
        con.unregister("_df")
    return daily, g


def write_summary(daily: pd.DataFrame, gaps: pd.DataFrame, out_dir) -> dict:
    """Writes recon_daily.csv and recon_summary.md; returns the headline numbers."""
    from pathlib import Path
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    daily.to_csv(out / "recon_daily.csv", index=False)
    closed, pend = gaps[~gaps["pending"]], gaps[gaps["pending"]]
    pay = gaps[gaps["payment_usd"] > 0]
    h = {
        "days": int(len(gaps)), "pending_days": int(len(pend)),
        "mediation_records": int(closed["mediation_records"].sum()),
        "lost_records_mediation_to_rating": int(closed["lost_records_mediation_to_rating"].sum()),
        "gap_usd_mediation_to_rating": round(float(closed["gap_usd_mediation_to_rating"].sum()), 2),
        "gap_usd_rating_to_billing": round(float(closed["gap_usd_rating_to_billing"].sum()), 2),
        "mediation_usd": round(float(closed["mediation_usd"].sum()), 2),
        "pending_records_not_yet_rated": int(pend["lost_records_mediation_to_rating"].sum()),
        "pending_usd_not_yet_rated": round(float(pend["gap_usd_mediation_to_rating"].sum()), 2),
        "payments_usd": round(float(pay["payment_usd"].sum()), 2), "billing_usd": round(float(gaps["billing_usd"].sum()), 2),
    }
    top = closed.reindex(closed["gap_usd_mediation_to_rating"].abs().sort_values(ascending=False).index).head(5)
    md = ["# Daily reconciliation summary (SYNTHETIC data)", "",
          f"Days: {h['days']} ({h['pending_days']} pending days inside the lag window are excluded from the loss figures).", "",
          "| Headline (closed days) | Value |", "|---|---|",
          f"| Unique CDRs in mediation | {h['mediation_records']:,} |",
          f"| CDRs that never reached rating | {h['lost_records_mediation_to_rating']:,} |",
          f"| USD gap mediation -> rating (unbilled usage + net misrating) | {h['gap_usd_mediation_to_rating']:,.2f} of {h['mediation_usd']:,.2f} |",
          f"| USD gap rating -> billing (net prepaid deduction mismatch) | {h['gap_usd_rating_to_billing']:,.2f} |",
          f"| Pending tail: CDRs not yet rated (not leaks) | {h['pending_records_not_yet_rated']:,} (USD {h['pending_usd_not_yet_rated']:,.2f}) |",
          f"| Payments received, whole window (USD) | {h['payments_usd']:,.2f} |", "",
          "## Days with the largest mediation -> rating USD gap", "",
          "| Day | Mediation recs | Rated recs | Lost recs | USD gap |", "|---|---|---|---|---|"]
    for _, r in top.iterrows():
        md.append(f"| {str(r['day'])[:10]} | {int(r['mediation_records']):,} | {int(r['rating_records']):,} | {int(r['lost_records_mediation_to_rating']):,} | {r['gap_usd_mediation_to_rating']:,.2f} |")
    (out / "recon_summary.md").write_text("\n".join(md) + "\n")
    return h
