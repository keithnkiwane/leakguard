"""python -m leakguard.universal [--out DIR]  ->  runs every universal pack on its SYNTHETIC data and writes
DIR/<pack>/ (default: the package's samples/ folder used by the live API) {agreements,events,charges,settlements,ground_truth}.csv, findings.json and DIR/results.json."""
import argparse
import json
from pathlib import Path

from .core import run_pack
from .packs import UNIVERSAL_PACKS


def pack_report(name, mod, res):
    rules = []
    for r in mod.RULES:
        m = res["results"][r.id]
        rules.append({**r.describe(), "metrics": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}})
    t = res["tables"]
    return {"pack": name, "title": mod.TITLE, "summary": mod.SUMMARY, "mapping": mod.MAPPING, "synthetic": True,
            "rows": {k: len(v) for k, v in t.items()}, "ground_truth_records": len(res["ground_truth"]),
            "true_loss_usd": round(float(res["ground_truth"]["true_loss_usd"].sum()), 2),
            "findings": len(res["findings"]), "estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in res["findings"]), 2),
            "rules": rules}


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
