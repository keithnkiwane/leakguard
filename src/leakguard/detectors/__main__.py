"""Runner: python -m leakguard.detectors --db data/leakguard.duckdb --out data
Runs the daily reconciliation and all six detectors, writes a 'findings' table into the database and findings.json."""
import argparse
import json
import time
from pathlib import Path

import duckdb
import pandas as pd

from ..recon import run_recon, write_summary
from . import detect_all
from .base import Params


def save_findings(con, findings: dict, out: Path) -> pd.DataFrame:
    rows = [f.to_dict() for fs in findings.values() for f in fs]
    (out / "findings.json").write_text(json.dumps(rows, indent=1))
    df = pd.DataFrame([{**{k: r[k] for k in ("id", "leak_type", "estimated_loss_usd", "confidence")},
                       "n_affected": len(r["affected_ids"]), "affected_ids": r["affected_ids"],
                       "evidence": json.dumps(r["evidence"])} for r in rows],
                      columns=["id", "leak_type", "estimated_loss_usd", "confidence", "n_affected", "affected_ids", "evidence"])
    con.register("_f", df)
    con.execute("CREATE OR REPLACE TABLE findings AS SELECT * FROM _f")
    con.unregister("_f")
    return df


def main() -> None:
    ap = argparse.ArgumentParser(description="Run LeakGuard reconciliation + detectors on a generated DuckDB (SYNTHETIC data).")
    ap.add_argument("--db", default="data/leakguard.duckdb")
    ap.add_argument("--out", default="data")
    args = ap.parse_args()
    out = Path(args.out)
    con = duckdb.connect(args.db)
    t0 = time.time()
    daily, gaps = run_recon(con)
    head = write_summary(daily, gaps, out)
    t1 = time.time()
    findings = detect_all(con, Params())
    df = save_findings(con, findings, out)
    print(f"recon {t1 - t0:.1f}s, detectors {time.time() - t1:.1f}s")
    print(json.dumps(head, indent=1))
    print(df.groupby("leak_type").agg(findings=("id", "count"), est_loss_usd=("estimated_loss_usd", "sum")).round(2).to_string())
    con.close()


if __name__ == "__main__":
    main()
