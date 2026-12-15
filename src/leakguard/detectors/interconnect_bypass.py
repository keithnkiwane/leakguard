"""Detector 4 - interconnect bypass (SIM-box), score-based.
A SIM-day with at least N outgoing voice calls gets one point per behavioural signal:
  1. most calls go to different numbers (unique ratio)      2. many distinct numbers in absolute terms
  3. calls around the clock (night share 00:00-05:59)       4. almost nothing but voice (no SMS / data use)
A day with >= simbox_min_score points is suspicious; a SIM needs several suspicious days.
Call centres have the volume but reuse a few numbers, work office hours and keep normal SMS/data use, so they score <= 2.
Outbound telemarketing lines call many unique numbers but in daytime with normal SMS/data use: also <= 2."""
from .base import Finding, Params, number, query, sample_rows

LEAK = "interconnect_bypass"


def days_sql(p: Params) -> str:
    return f"""WITH day_stats AS (
  SELECT sub_id, d,
         count(*) FILTER (WHERE event_type = 'voice' AND b_number IS NOT NULL) AS calls,
         count(DISTINCT b_number) FILTER (WHERE event_type = 'voice') AS distinct_numbers,
         count(*) FILTER (WHERE event_type = 'voice' AND hour(start_ts) < 6) AS night_calls,
         count(*) FILTER (WHERE event_type = 'voice') * 1.0 / count(*) AS voice_share,
         avg(duration_sec) FILTER (WHERE event_type = 'voice') AS avg_seconds
  FROM priced_cdr GROUP BY sub_id, d
), scored AS (
  SELECT *, distinct_numbers * 1.0 / calls AS unique_ratio, night_calls * 1.0 / calls AS night_share,
         (distinct_numbers * 1.0 / calls >= {p.simbox_min_unique_ratio})::INT
       + (distinct_numbers >= {p.simbox_min_distinct})::INT
       + (night_calls * 1.0 / calls >= {p.simbox_min_night_share})::INT
       + (voice_share >= {p.simbox_min_voice_share})::INT AS score
  FROM day_stats WHERE calls >= {p.simbox_min_calls_per_day}
)
SELECT * FROM scored WHERE score >= {p.simbox_min_score} ORDER BY sub_id, d"""


def detect(con, p: Params) -> list:
    d_sql = days_sql(p)
    calls_sql = f"""WITH bad_days AS ({d_sql})
SELECT c.cdr_id, c.sub_id, c.d, c.start_ts, c.duration_sec, c.b_number
FROM priced_cdr c JOIN bad_days b ON b.sub_id = c.sub_id AND b.d = c.d
WHERE c.event_type = 'voice' ORDER BY c.cdr_id"""
    days, calls = query(con, d_sql), query(con, calls_sql)
    out = []
    for sub, g in days.groupby("sub_id", sort=True):
        if len(g) < p.simbox_min_days:
            continue
        c = calls[calls["sub_id"] == sub]
        minutes = c["duration_sec"].sum() / 60
        out.append(Finding("", LEAK, c["cdr_id"].tolist(), minutes * p.lost_usd_per_min,
                           round(min(0.99, 0.6 + 0.08 * float(g["score"].mean()) + 0.005 * len(g)), 2), {
            "queries": [d_sql, calls_sql], "sample_rows": sample_rows(c),
            "summary": {"sub_id": sub, "suspicious_days": len(g), "calls": len(c), "minutes": round(minutes, 1),
                        "unique_numbers": int(c["b_number"].nunique()), "avg_calls_per_day": round(float(g["calls"].mean()), 1),
                        "avg_unique_ratio": round(float(g["unique_ratio"].mean()), 2),
                        "avg_night_share": round(float(g["night_share"].mean()), 2),
                        "avg_voice_share": round(float(g["voice_share"].mean()), 2),
                        "avg_signal_score": round(float(g["score"].mean()), 2),
                        "loss_basis": f"minutes x {p.lost_usd_per_min} USD/min unpaid termination fee"},
        }))
    return number("B", out)
