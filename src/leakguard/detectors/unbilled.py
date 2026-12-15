"""Detector 1 - unbilled usage.
Rule: a de-duplicated CDR that is old enough (outside the lag window) but has no billing record is unbilled.
Mediation files are flagged when a large share of their CDRs are unbilled; isolated misses and the pending tail are ignored."""
from .base import Finding, Params, number, query, sample_rows

LEAK = "unbilled_usage"


def detect(con, p: Params) -> list:
    old = f"p.ingested_ts <= (SELECT ts FROM as_of) - INTERVAL {p.lag_days} DAY"
    files_sql = f"""SELECT p.mediation_file, count(*) AS n_cdrs,
       count(*) FILTER (WHERE b.cdr_id IS NULL) AS n_missing,
       sum(p.exp_usd) FILTER (WHERE b.cdr_id IS NULL) AS loss_usd
FROM priced_cdr p LEFT JOIN billing_records b ON b.cdr_id = p.cdr_id
WHERE {old}
GROUP BY 1
HAVING n_missing >= {p.unbilled_min_missing} AND n_missing * 1.0 / n_cdrs >= {p.unbilled_min_share}
ORDER BY 1"""
    ids_sql = f"""WITH flagged AS ({files_sql})
SELECT p.mediation_file, p.cdr_id, p.d, p.event_type, p.exp_usd
FROM priced_cdr p JOIN flagged f ON f.mediation_file = p.mediation_file
WHERE {old} AND NOT EXISTS (SELECT 1 FROM billing_records b WHERE b.cdr_id = p.cdr_id)
ORDER BY p.cdr_id"""
    files, missing = query(con, files_sql), query(con, ids_sql)
    out = []
    for _, f in files.iterrows():
        rows = missing[missing["mediation_file"] == f["mediation_file"]]
        share = f["n_missing"] / f["n_cdrs"]
        out.append(Finding("", LEAK, rows["cdr_id"].tolist(), f["loss_usd"], round(0.6 + 0.39 * share, 2), {
            "queries": [files_sql, ids_sql],
            "sample_rows": sample_rows(rows),
            "summary": {"mediation_file": f["mediation_file"], "cdrs_in_file": int(f["n_cdrs"]), "unbilled": int(f["n_missing"]),
                        "unbilled_share": round(share, 3), "lag_days_excluded": p.lag_days,
                        "reasoning": "CDRs de-duplicated; CDRs inside the lag window are ignored; loss priced from the plan rate (promo-aware), LRD-free because priced in USD."},
        }))
    return number("U", out)
