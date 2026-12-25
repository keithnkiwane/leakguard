"""LeakGuard on real public NYC TLC Yellow Taxi trip records (January 2025).

Source : NYC Taxi & Limousine Commission trip records
         https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-01.parquet
Slice  : every trip whose pick-up is on Monday 2025-01-06 (one full day, all vendors).

Mapping onto LeakGuard's canonical chain (agreements -> events -> charges -> settlements),
run through the unchanged universal engine with the telecom pack's default rules (TEL-01..TEL-04):

  trip row (fare >= 0)          -> one event + one charge
  VendorID                      -> counterparty
  RatecodeID 2 (JFK flat fare)  -> item 'voice_min'; agreement per_unit rate 70.00 (the published JFK flat fare)
  any other RatecodeID          -> item 'sms'; agreement pct_of_value rate 1.0 on the metered fare, so the
                                   expected amount is the recorded meter fare (no independent tariff exists
                                   in the file for metered trips, so the rate rule cannot flag them by design)
  charge amount                 -> fare_amount (the meter / flat fare part of the trip)
  positive row that has a matching negative reversal row (same vendor, pick-up, drop-off, zones, distance,
    same absolute fare, negative fare)                                   -> status 'reversed'
  payment_type 3 (No charge)    -> status 'waived', approved_by blank (TLC file records no approver)
  payment_type 4 (Dispute)      -> status 'disputed'
  otherwise                     -> status 'billed'
  settlements                   -> none (the TLC file has no separate collections ledger)

A reversal row is a negative copy of an earlier trip; it is not itself an event. Negative rows with no
positive twin inside the slice are counted and reported, not mapped.

Run from the repo root (raw parquet is downloaded into benchmarks/data/, not committed):

  bash benchmarks/download_data.sh
  python benchmarks/benchmark_leakguard_nyc_taxi.py

Generated output is written to benchmarks/results/ (gitignored). The committed summary
is benchmarks/leakguard_nyc_results.json.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE  # benchmarks/data/ and benchmarks/results/ live next to this script
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from leakguard.universal.core import connect, detect, disputed_report, with_overbilling  # noqa: E402
from leakguard.universal.packs import telecom  # noqa: E402

DAY = "2025-01-06"
AS_OF = "2025-01-31"
JFK_FLAT_FARE = 70.0
SRC = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-01.parquet"


def main():
    t0 = time.time()
    raw = pd.read_parquet(ROOT / "data" / "yellow_tripdata_2025-01.parquet")
    s = raw[(raw.tpep_pickup_datetime >= DAY) & (raw.tpep_pickup_datetime < pd.Timestamp(DAY) + pd.Timedelta(days=1))].copy()
    s = s.reset_index().rename(columns={"index": "src_row"})
    s["key"] = (s.VendorID.astype(str) + "|" + s.tpep_pickup_datetime.astype(str) + "|" + s.tpep_dropoff_datetime.astype(str)
                + "|" + s.PULocationID.astype(str) + "|" + s.DOLocationID.astype(str) + "|" + s.trip_distance.astype(str)
                + "|" + s.fare_amount.abs().round(2).astype(str))
    neg = s[s.fare_amount < 0]
    pos_keys = set(s.loc[s.fare_amount >= 0, "key"])
    reversed_keys = set(neg.key) & pos_keys
    orphan_neg = int((~neg.key.isin(pos_keys)).sum())

    trips = s[s.fare_amount >= 0].copy()
    trips["is_reversed"] = trips.key.isin(reversed_keys)
    # a key can appear twice as positive; only pair as many positives as there are negative twins
    neg_count = neg[neg.key.isin(reversed_keys)].groupby("key").size()
    trips["rank_in_key"] = trips.groupby("key").cumcount()
    trips["is_reversed"] = trips.is_reversed & (trips.rank_in_key < trips.key.map(neg_count).fillna(0))

    jfk = trips.RatecodeID == 2
    trips["item"] = jfk.map({True: "voice_min", False: "sms"})
    trips["cp"] = "VENDOR-" + trips.VendorID.astype(str)
    trips["event_id"] = "T" + trips.src_row.astype(str)
    trips["date"] = trips.tpep_pickup_datetime.dt.strftime("%Y-%m-%d")
    status = pd.Series("billed", index=trips.index)
    status[trips.payment_type == 4] = "disputed"
    status[trips.payment_type == 3] = "waived"
    status[trips.is_reversed] = "reversed"
    trips["status"] = status

    vendors = sorted(trips.cp.unique())
    agreements = pd.DataFrame(
        [{"agreement_id": f"AG-{v}-jfk", "counterparty": v, "item": "voice_min", "basis": "per_unit", "rate": JFK_FLAT_FARE} for v in vendors]
        + [{"agreement_id": f"AG-{v}-meter", "counterparty": v, "item": "sms", "basis": "pct_of_value", "rate": 1.0} for v in vendors])
    events = pd.DataFrame({"event_id": trips.event_id, "ts": trips.date, "counterparty": trips.cp, "item": trips.item,
                           "qty": 1.0, "value": trips.fare_amount.astype(float), "source": "system"})
    charges = pd.DataFrame({"charge_id": "C" + trips.src_row.astype(str), "event_id": trips.event_id, "counterparty": trips.cp,
                            "item": trips.item, "ts": trips.date, "due_ts": trips.date,
                            "amount": trips.fare_amount.astype(float), "status": trips.status, "approved_by": ""})
    settlements = pd.DataFrame(columns=["settlement_id", "charge_id", "ts", "amount"])

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    mapped = out / "mapped"
    mapped.mkdir(exist_ok=True)
    for name, df in [("agreements", agreements), ("events", events), ("charges", charges), ("settlements", settlements)]:
        df.to_csv(mapped / f"{name}.csv", index=False)

    t1 = time.time()
    rules = with_overbilling(telecom.RULES)
    con = connect({"agreements": agreements, "events": events, "charges": charges, "settlements": settlements})
    findings = detect(con, rules, "telecom", AS_OF)
    disputed = disputed_report(con, rules, AS_OF)
    engine_s = time.time() - t1
    (out / "leakguard_nyc_findings.json").write_text(json.dumps(findings, indent=1, default=str))

    by_rule = {}
    for r in rules:
        fs = [f for f in findings if f["rule_id"] == r.id]
        by_rule[r.id] = {"name": r.name, "kind": r.kind, "findings": len(fs),
                         "records": sum(f["n_affected"] for f in fs),
                         "estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in fs), 2)}

    # independent cross-check: count the same conditions directly in the source rows with pandas
    chk = {
        "reversed_trips_in_mapping": int((trips.status == "reversed").sum()),
        "no_charge_payment_type_3_not_reversed": int((trips.status == "waived").sum()),
        "disputed_payment_type_4_not_reversed": int((trips.status == "disputed").sum()),
        "jfk_trips_fare_below_70_billed_or_disputed": int((jfk & (trips.fare_amount < JFK_FLAT_FARE - 0.05)
                                                          & trips.status.isin(["billed", "disputed"])).sum()),
        "jfk_trips_total": int(jfk.sum()),
        "zero_fare_with_distance_gt_0": int(((trips.fare_amount == 0) & (trips.trip_distance > 0)).sum()),
    }
    flagged = {rid: sorted(i for f in findings if f["rule_id"] == rid for i in f["affected_ids"]) for rid in by_rule}
    (out / "leakguard_flagged_ids.json").write_text(json.dumps(flagged))

    summary = {
        "engine": "LeakGuard (universal engine, telecom pack rules, default thresholds)",
        "engine_commit": subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "dataset": {"name": "NYC TLC Yellow Taxi Trip Records, January 2025", "source_url": SRC,
                    "file_rows": int(len(raw)), "slice": f"pick-ups on {DAY}", "slice_rows": int(len(s)),
                    "negative_reversal_rows": int(len(neg)), "negative_rows_without_positive_twin_in_slice": orphan_neg,
                    "mapped_trips_events_and_charges": int(len(trips))},
        "as_of": AS_OF,
        "charge_status_counts": {k: int(v) for k, v in trips.status.value_counts().items()},
        "by_rule": by_rule,
        "recoverable_findings": sum(1 for f in findings if f["category"] == "recoverable"),
        "recoverable_records": sum(f["n_affected"] for f in findings if f["category"] == "recoverable"),
        "recoverable_estimated_usd": round(sum(f["estimated_loss_usd"] for f in findings if f["category"] == "recoverable"), 2),
        "disputed_report": {k: v for k, v in disputed.items() if k != "items"},
        "independent_cross_check_counts": chk,
        "engine_seconds": round(engine_s, 2),
        "runtime_seconds": round(time.time() - t0, 2),
    }
    (out / "leakguard_nyc_results.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
