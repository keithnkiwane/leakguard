"""CLI: python -m leakguard.datagen --config config/default.toml --out data"""
import argparse
import time
from pathlib import Path

from ..config import load_config
from .generate import generate
from .io import write_all


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate SYNTHETIC Mano Telecom data + ground truth.")
    ap.add_argument("--config", default=None)
    ap.add_argument("--out", default="data")
    ap.add_argument("--csv", action="store_true", help="also write every table as CSV")
    args = ap.parse_args()
    cfg = load_config(args.config)
    t0 = time.time()
    tables = generate(cfg)
    gen_s = time.time() - t0
    write_all(tables, Path(args.out), cfg, csv=args.csv, extra={"generate_seconds": round(gen_s, 1)})
    print(f"generated in {gen_s:.1f}s, total {time.time() - t0:.1f}s -> {args.out}")
    for k, v in tables.items():
        print(f"  {k:20s} {len(v):>10,d}")
    gt = tables["ground_truth"]
    print(gt.groupby("leak_type").agg(incidents=("leak_id", "count"), true_loss_usd=("true_loss_usd", "sum")).round(2).to_string())


if __name__ == "__main__":
    main()
