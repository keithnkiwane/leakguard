"""Record-level scoring against ground truth (pure Python, same definitions as evals/metrics.py)."""
TP_OVERLAP = 0.5


def score(gt_rows: list, findings: list, universe: int) -> dict:
    """gt_rows: dicts with affected_ids (';'-joined) and true_loss_usd, for ONE rule. findings: dicts for that rule."""
    incidents = [set(str(g["affected_ids"]).split(";")) for g in gt_rows]
    losses = [float(g["true_loss_usd"]) for g in gt_rows]
    gt_ids = set().union(*incidents) if incidents else set()
    flagged = set().union(*[set(f["affected_ids"]) for f in findings]) if findings else set()
    tp, fp = len(gt_ids & flagged), len(flagged - gt_ids)
    true_loss = sum(losses)
    tp_findings = [f for f in findings if f["affected_ids"] and len(set(f["affected_ids"]) & gt_ids) >= TP_OVERLAP * len(f["affected_ids"])]
    caught = sum(l * len(ids & flagged) / len(ids) for ids, l in zip(incidents, losses) if ids)
    return {
        "findings": len(findings), "tp_findings": len(tp_findings), "incidents": len(incidents),
        "flagged_records": len(flagged), "true_records": len(gt_ids),
        "precision": tp / len(flagged) if flagged else None,
        "recall": tp / len(gt_ids) if gt_ids else None,
        "fpr": fp / max(universe - len(gt_ids), 1),
        "true_loss_usd": true_loss,
        "est_loss_all_usd": sum(float(f["estimated_loss_usd"]) for f in findings),
        "est_loss_tp_pct": sum(float(f["estimated_loss_usd"]) for f in tp_findings) / true_loss if true_loss else None,
        "caught_loss_pct": caught / true_loss if true_loss else None,
    }
