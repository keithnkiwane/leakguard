"""Small stdlib statistics helpers for the evaluation story.

Definitions (record level unless stated):
  alert                     = one finding (a group of flagged records for one rule and counterparty)
  flagged records           = distinct record ids in the alerts
  false positives (FP)      = flagged records that are not true leak records
  alerts per true leak      = flagged records / true leak records   (records an analyst must review per true leak record)
  analyst hours             = flagged records x MINUTES_PER_RECORD / 60.
                              MINUTES_PER_RECORD is an ASSUMPTION (default 5 minutes per flagged record), configurable.
  Wilson interval           = 95% score interval for recall (true leak records caught / true leak records).
"""
import math

MINUTES_PER_RECORD = 5.0
MINUTES_NOTE = ("ASSUMPTION: {m:g} minutes of analyst time per flagged record (configurable: minutes_per_record). "
                "Not measured from real analysts.")


def wilson(k: int, n: int, z: float = 1.959963984540054):
    """95% Wilson score interval for k successes out of n. Returns (low, high) or (None, None) if n == 0."""
    if not n:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def workload(flagged: int, tp_records: int, true_records: int, minutes: float = MINUTES_PER_RECORD) -> dict:
    return {
        "flagged_records": flagged,
        "true_positive_records": tp_records,
        "false_positive_records": flagged - tp_records,
        "true_leak_records": true_records,
        "precision": tp_records / flagged if flagged else None,
        "recall": tp_records / true_records if true_records else None,
        "alerts_per_true_leak": flagged / true_records if true_records else None,
        "minutes_per_record_assumption": minutes,
        "analyst_hours": flagged * minutes / 60.0,
    }


def from_rule_metrics(metrics: list, minutes: float = MINUTES_PER_RECORD) -> dict:
    """Aggregate per-rule score() dicts (evals.metrics / universal.score) into workload numbers."""
    flagged = sum(m["flagged_records"] for m in metrics)
    true_records = sum(m["true_records"] for m in metrics)
    tp = sum(round((m["precision"] or 0) * m["flagged_records"]) for m in metrics)
    out = workload(flagged, tp, true_records, minutes)
    out["alerts"] = sum(m["findings"] for m in metrics)
    tl = sum(m["true_loss_usd"] for m in metrics)
    out["caught_loss_pct"] = sum(m["true_loss_usd"] * (m["caught_loss_pct"] or 0) for m in metrics) / tl if tl else None
    out["true_loss_usd"] = tl
    return out


def recall_ci(m: dict):
    k = round((m["recall"] or 0) * m["true_records"]) if m["true_records"] else 0
    return wilson(k, m["true_records"])
