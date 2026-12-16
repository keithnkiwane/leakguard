"""python -m leakguard.universal [--out DIR]  ->  runs every universal pack on its SYNTHETIC data and writes
DIR/<pack>/ (default: the package's samples/ folder used by the live API) {agreements,events,charges,settlements,ground_truth}.csv, findings.json and DIR/results.json."""
import argparse
import json
from pathlib import Path

from .core import run_pack
from .packs import UNIVERSAL_PACKS


def pack_report(name, mod, res):
    rules = []
    from .core import with_overbilling
    from .stats import MINUTES_NOTE, from_rule_metrics, recall_ci
    all_rules = with_overbilling(mod.RULES)
    for r in all_rules:
        m = res["results"][r.id]
        lo, hi = recall_ci(m)
        rules.append({**r.describe(), "metrics": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()},
                      "recall_wilson95": [None if lo is None else round(lo, 4), None if hi is None else round(hi, 4)]})
    gt = res["ground_truth"]
    recoverable_rules = [r for r in rules if r["kind"] != "overbilling"]
    over_rules = [r for r in rules if r["kind"] == "overbilling"]
    t = res["tables"]
    rec_findings = [f for f in res["findings"] if f.get("category", "recoverable") == "recoverable"]
    return {"pack": name, "title": mod.TITLE, "summary": mod.SUMMARY, "mapping": mod.MAPPING, "synthetic": True,
            "as_of": res.get("as_of"), "rows": {k: len(v) for k, v in t.items()},
            "ground_truth_records": int((gt["leak_type"] != "overbilling").sum()),
            "true_loss_usd": round(float(gt.loc[gt["leak_type"] != "overbilling", "true_loss_usd"].sum()), 2),
            "findings": len(rec_findings), "estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in rec_findings), 2),
            "overbilling_risk": {"findings": len(res["findings"]) - len(rec_findings),
                                 "amount_usd": round(sum(f["estimated_loss_usd"] for f in res["findings"] if f.get("category") == "overbilling_risk"), 2),
                                 "true_records": int((gt["leak_type"] == "overbilling").sum()),
                                 "note": "Charged above the agreed rate: customer-overbilling risk, NOT counted as recoverable leakage."},
            "disputed": {k: v for k, v in res.get("disputed", {}).items() if k != "items"},
            "workload": {k: (round(v, 4) if isinstance(v, float) else v)
                         for k, v in from_rule_metrics([r["metrics"] for r in recoverable_rules]).items()},
            "workload_note": MINUTES_NOTE.format(m=5.0),
            "rules": recoverable_rules, "overbilling_rules": over_rules}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "samples"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    summary = {}
    for name, mod in UNIVERSAL_PACKS.items():
        res = run_pack(mod)
        d = out / name
        d.mkdir(parents=True, exist_ok=True)
        for k, df in res["tables"].items():
            df.to_csv(d / f"{k}.csv", index=False)
        res["ground_truth"].to_csv(d / "ground_truth.csv", index=False)
        (d / "findings.json").write_text(json.dumps(res["findings"], indent=1, default=str))
        summary[name] = rep = pack_report(name, mod, res)
        print(name, "rows", rep["rows"], "gt", rep["ground_truth_records"], "findings", rep["findings"],
              "true USD", rep["true_loss_usd"], "est USD", rep["estimated_loss_usd"])
        for r in rep["rules"]:
            m = r["metrics"]
            print("  ", r["id"], r["name"], "P", m["precision"], "R", m["recall"], "caught", m["caught_loss_pct"],
                  "fpr", m["fpr"], "true USD", m["true_loss_usd"], "est", m["est_loss_all_usd"])
    (out / "results.json").write_text(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
