"""Writing the generated tables: a DuckDB database (+ optional CSV) and ground_truth.csv."""
import json
from pathlib import Path

import duckdb

NOTICE = "SYNTHETIC DATA. Fictional operator 'Mano Telecom'. No real customer, company or transaction."
DATE_COLS = {"exchange_rates": ["rate_date"], "billing_records": ["billing_date"], "bank_ledger": ["value_date"],
             "subscribers": ["activation_date"]}


def write_all(tables: dict, out: Path, cfg: dict, csv: bool = False, extra: dict | None = None) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    db = out / "leakguard.duckdb"
    if db.exists():
        db.unlink()
    con = duckdb.connect(str(db))
    for name, df in tables.items():
        if name == "ground_truth":
            continue
        con.register("_t", df)
        con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM _t')
        con.unregister("_t")
        for c in DATE_COLS.get(name, []):
            con.execute(f'ALTER TABLE "{name}" ALTER "{c}" TYPE DATE')
        if csv:
            con.execute(f"COPY \"{name}\" TO '{out / (name + '.csv')}' (HEADER, DELIMITER ',')")
    con.execute("CREATE TABLE _synthetic_notice AS SELECT ? AS notice, ? AS config_json", [NOTICE, json.dumps(cfg, sort_keys=True)])
    con.close()
    tables["ground_truth"].to_csv(out / "ground_truth.csv", index=False)
    manifest = {"notice": NOTICE, "seed": cfg["general"]["seed"],
                "rows": {k: int(len(v)) for k, v in tables.items()}, **(extra or {})}
    (out / "run_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
