"""Detector 4 - interconnect bypass (SIM-box).
Rule: a SIM-day is suspicious when it makes >= N voice calls, they are short, and almost every call goes to a different number.
Call-centre lines have the volume but few unique numbers, so they are not flagged. A SIM needs several such days."""
from leakguard.detectors.base import Finding, Params, number, query, sample_rows

LEAK = "interconnect_bypass"


def detect(con, p: Params) -> list:
    days_sql = f"""SELECT sub_id, d, count(*) AS calls, avg(duration_sec) AS avg_seconds,
       count(DISTINCT b_number) AS unique_numbers, count(DISTINCT b_number) * 1.0 / count(*) AS unique_ratio
FROM priced_cdr
WHERE event_type = 'voice' AND b_number IS NOT NULL
GROUP BY sub_id, d
HAVING calls >= {p.simbox_min_calls_per_day} AND avg_seconds <= {p.simbox_max_avg_seconds}
   AND unique_ratio >= {p.simbox_min_unique_ratio}
ORDER BY sub_id, d"""
    calls_sql = f"""WITH bad_days AS ({days_sql})
SELECT c.cdr_id, c.sub_id, c.d, c.duration_sec, c.b_number
FROM priced_cdr c JOIN bad_days b ON b.sub_id = c.sub_id AND b.d = c.d
WHERE c.event_type = 'voice' AND c.duration_sec <= {p.simbox_max_avg_seconds}
ORDER BY c.cdr_id"""
    days, calls = query(con, days_sql), query(con, calls_sql)
    out = []
    for sub, g in days.groupby("sub_id", sort=True):
        if len(g) < p.simbox_min_days:
            continue
        c = calls[calls["sub_id"] == sub]
        minutes = c["duration_sec"].sum() / 60
        out.append(Finding("", LEAK, c["cdr_id"].tolist(), minutes * p.lost_usd_per_min, round(min(0.99, 0.85 + 0.01 * len(g)), 2), {
            "queries": [days_sql, calls_sql], "sample_rows": sample_rows(c),
            "summary": {"sub_id": sub, "suspicious_days": len(g), "calls": len(c), "minutes": round(minutes, 1),
                        "unique_numbers": int(c["b_number"].nunique()), "avg_calls_per_day": round(float(g["calls"].mean()), 1),
                        "loss_basis": f"minutes x {p.lost_usd_per_min} USD/min unpaid termination fee"},
        }))
    return number("B", out)
