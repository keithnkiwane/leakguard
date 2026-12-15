"""Detector metrics, computed per leak type at RECORD level (each affected record id is one unit).

- precision           = flagged records that are true leak records / all flagged records
- recall              = true leak records that were flagged / all true leak records
- fpr                 = flagged records that are NOT leak records / all non-leak records of that entity type
- est_loss_tp_pct     = estimated loss of true-positive findings / true loss   (a finding is a true positive when
                        at least half of its records are true leak records of that type)
- caught_loss_pct     = sum over incidents of (true loss x share of its records flagged) / true loss
"""
import pandas as pd

ENTITY_OF = {"unbilled_usage": "cdr", "interconnect_bypass": "cdr", "misrating": "bill", "prepaid_mismatch": "deduction",
             "float_mismatch": "topup", "commission_abuse": "txn"}
UNIVERSE_SQL = {
    "cdr": "SELECT count(DISTINCT cdr_id) FROM cdrs",
    "bill": "SELECT count(*) FROM billing_records",
    "deduction": "SELECT count(*) FROM prepaid_deductions",
    "topup": "SELECT count(*) FROM agent_float_ledger WHERE entry_type = 'float_topup'",
    "txn": "SELECT count(DISTINCT txn_id) FROM momo_transactions",
}
TP_OVERLAP = 0.5


def ids_of(gt_rows: pd.DataFrame) -> list:
    return [set(s.split(";")) for s in gt_rows["affected_ids"]]


def score(gt_rows: pd.DataFrame, findings: list, universe: int) -> dict:
    """gt_rows: ground-truth incidents of ONE leak type. findings: dicts with affected_ids and estimated_loss_usd."""
    incidents = ids_of(gt_rows)
    losses = gt_rows["true_loss_usd"].astype(float).tolist()
    gt_ids = set().union(*incidents) if incidents else set()
    flagged = set().union(*[set(f["affected_ids"]) for f in findings]) if findings else set()
    tp, fp = len(gt_ids & flagged), len(flagged - gt_ids)
    true_loss = sum(losses)
    tp_findings = [f for f in findings if f["affected_ids"] and len(set(f["affected_ids"]) & gt_ids) >= TP_OVERLAP * len(f["affected_ids"])]
    caught = sum(l * len(ids & flagged) / len(ids) for ids, l in zip(incidents, losses) if ids)
    negatives = max(universe - len(gt_ids), 1)
    return {
        "findings": len(findings), "tp_findings": len(tp_findings), "incidents": len(incidents),
        "flagged_records": len(flagged), "true_records": len(gt_ids),
        "precision": tp / len(flagged) if flagged else None,
        "recall": tp / len(gt_ids) if gt_ids else None,
        "fpr": fp / negatives,
        "true_loss_usd": true_loss,
        "est_loss_all_usd": sum(float(f["estimated_loss_usd"]) for f in findings),
        "est_loss_tp_pct": sum(float(f["estimated_loss_usd"]) for f in tp_findings) / true_loss if true_loss else None,
        "caught_loss_pct": caught / true_loss if true_loss else None,
    }


def score_all(con, gt: pd.DataFrame, findings_by_type: dict) -> dict:
    out = {}
    for lt, ent in ENTITY_OF.items():
        universe = con.execute(UNIVERSE_SQL[ent]).fetchone()[0]
        out[lt] = score(gt[gt["leak_type"] == lt], findings_by_type.get(lt, []), universe)
    return out
