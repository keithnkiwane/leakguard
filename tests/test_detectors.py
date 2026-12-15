"""Unit tests per detector on hand-made fixtures: true positive, noise that must NOT be flagged, edge cases."""
import json
from pathlib import Path

import pytest
from helpers import DB, VOICE

from leakguard.detectors import detect_all, interconnect_bypass, misrating, prepaid_mismatch, unbilled
from leakguard.detectors import commission_abuse, float_mismatch
from leakguard.detectors.__main__ import save_findings
from leakguard.detectors.base import Params, prepare
from leakguard.recon import run_recon, write_summary

P = Params()
D5 = "2026-06-05 10:00:00"


def run(db, mod):
    prepare(db.con)
    return mod.detect(db.con, P)


# ---------------------------------------------------------------- unbilled
def test_unbilled_flags_file_and_prices_loss():
    db = DB(); db.marker()
    for i in range(30):
        db.cdr(f"C{i}", D5, file="BAD")
        if i < 5:
            db.bill(f"C{i}")
    f, = run(db, unbilled)
    assert len(f.affected_ids) == 25 and f.leak_type == "unbilled_usage"
    assert f.estimated_loss_usd == pytest.approx(25 * 0.06)
    assert f.evidence["queries"] and f.evidence["sample_rows"] and f.confidence > 0.8


def test_unbilled_ignores_pending_tail():
    db = DB(); db.marker()
    for i in range(30):
        db.cdr(f"C{i}", "2026-06-19 10:00:00", file="TAIL")        # ingested inside the lag window of the last CDR
    assert run(db, unbilled) == []


def test_unbilled_dedupes_duplicate_cdrs():
    db = DB(); db.marker()
    for i in range(25):
        db.cdr(f"C{i}", D5, file="BAD")
        db.cdr(f"C{i}", D5, file="BAD", ingest="2026-06-05 12:00:00")   # mediation duplicate
    f, = run(db, unbilled)
    assert len(f.affected_ids) == 25 and f.estimated_loss_usd == pytest.approx(25 * 0.06)


def test_unbilled_isolated_misses_and_late_billed_cdrs_not_flagged():
    db = DB(); db.marker()
    for i in range(100):
        db.cdr(f"C{i}", D5, file="OK", ingest="2026-06-07 10:00:00" if i % 10 == 0 else D5)   # some arrive late
        if i >= 3:
            db.bill(f"C{i}")                                                                    # only 3 unbilled
    assert run(db, unbilled) == []


def test_unbilled_prices_with_promotion():
    db = DB(); db.marker()
    db.ins("promotions", ("PR_T", "PP_BASIC", "voice", "2026-06-05", "2026-06-05", 0.5))
    for i in range(25):
        db.cdr(f"C{i}", D5, file="BAD")
    f, = run(db, unbilled)
    assert f.estimated_loss_usd == pytest.approx(25 * 0.03)


# ---------------------------------------------------------------- misrating
def test_misrating_flags_wrong_plan_rate():
    db = DB()
    for i in range(3):
        db.cdr(f"C{i}", D5); db.bill(f"C{i}", rate=VOICE["PP_PLUS"], plan="PP_PLUS")
    f, = run(db, misrating)
    assert len(f.affected_ids) == 3 and f.estimated_loss_usd == pytest.approx(3 * 0.015)
    assert "under-rated" in f.evidence["summary"]["direction"]


def test_misrating_respects_promotions_and_rounding():
    db = DB()
    db.ins("promotions", ("PR_T", "PP_BASIC", "voice", "2026-06-05", "2026-06-05", 0.5))
    db.cdr("C1", D5); db.bill("C1", rate=0.03)                        # legit promo rate
    db.cdr("C2", "2026-06-06 10:00:00"); db.bill("C2", rate=0.0600005)  # rounding only
    assert run(db, misrating) == []


def test_misrating_overrating_and_missed_promo_are_flagged():
    db = DB()
    db.ins("promotions", ("PR_T", "PP_BASIC", "voice", "2026-06-05", "2026-06-05", 0.5))
    db.cdr("C1", D5); db.bill("C1", rate=0.06)                         # promo not applied = misrating (over-rated)
    db.sub("S2"); db.cdr("C2", "2026-06-06 10:00:00", sub="S2"); db.bill("C2", sub="S2", rate=0.07)
    fs = run(db, misrating)
    assert [f.evidence["summary"]["sub_id"] for f in fs] == ["S1", "S2"]
    assert all("over-rated" in f.evidence["summary"]["direction"] for f in fs)
    assert fs[1].estimated_loss_usd == pytest.approx(0.01)


# ---------------------------------------------------------------- prepaid mismatch
def test_prepaid_under_deduction_flagged():
    db = DB()
    db.cdr("C1", D5); db.bill("C1", rate=0.06); db.ded("C1", 0.03)
    f, = run(db, prepaid_mismatch)
    assert f.estimated_loss_usd == pytest.approx(0.03) and f.affected_ids == ["DC1"]


def test_prepaid_lrd_normalised_and_null_fx_handled():
    db = DB(); db.sub("S2", cur="LRD")
    db.cdr("C1", D5, sub="S2"); db.bill("C1", sub="S2", cur="LRD", fx=None); db.ded("C1", 12.0, sub="S2", cur="LRD")   # 12 LRD both, fx null
    db.cdr("C2", D5, sub="S2"); db.bill("C2", sub="S2", cur="LRD", fx=200.0); db.ded("C2", 24.0, sub="S2", cur="LRD")  # 2x deducted
    f, = run(db, prepaid_mismatch)
    assert f.affected_ids == ["DC2"] and f.estimated_loss_usd == pytest.approx(12 / 200)
    assert "over-deduction" in f.evidence["summary"]["direction"]


def test_prepaid_ignores_pending_postpaid_and_small_diffs():
    db = DB(); db.sub("S3", plan="PO_STD")
    db.cdr("C1", D5); db.ded("C1", 0.03)                                  # deduction but billing still pending
    db.cdr("C2", D5, sub="S3"); db.bill("C2", sub="S3", plan="PO_STD", rate=0.04)   # postpaid: no deduction at all
    db.cdr("C3", D5); db.bill("C3", rate=0.06); db.ded("C3", 0.0595)      # < 2% apart
    assert run(db, prepaid_mismatch) == []


# ---------------------------------------------------------------- interconnect bypass
def add_calls(db, sub, days, calls, dur, unique, null_b=False):
    n = 0
    for d in days:
        for i in range(calls):
            b = None if null_b else (23177000000 + (n if unique else i % 3))
            db.cdr(f"{sub}-{n}", f"2026-06-{d:02d} {i % 24:02d}:{i % 60:02d}:00", dur=dur, sub=sub, b=b)
            n += 1


def test_simbox_flags_short_unique_high_volume():
    db = DB(); add_calls(db, "S1", [3, 4, 5], 120, 10, unique=True)
    f, = run(db, interconnect_bypass)
    assert len(f.affected_ids) == 360 and f.estimated_loss_usd == pytest.approx(360 * 10 / 60 * 0.08)
    assert f.evidence["summary"]["suspicious_days"] == 3


def test_simbox_ignores_call_centre_nulls_and_short_history():
    db = DB()
    db.sub("CC"); add_calls(db, "CC", [3, 4, 5], 120, 10, unique=False)            # 24/7 voice-only volume, but 3 numbers
    db.sub("NUL"); add_calls(db, "NUL", [3, 4, 5], 120, 10, unique=True, null_b=True)   # no called numbers to judge
    db.sub("TWO"); add_calls(db, "TWO", [3, 4], 120, 10, unique=True)              # only 2 suspicious days
    db.sub("LOW"); add_calls(db, "LOW", [3, 4, 5], 15, 10, unique=True)            # volume below the gate
    assert run(db, interconnect_bypass) == []


def test_simbox_low_volume_with_repeated_numbers_flagged_by_score():
    db = DB()
    n = 0
    for d in (3, 4, 5, 6):
        for i in range(30):                                         # 30 calls/day, 24/7, ~60% to new numbers, 90 s calls
            b = 23177000000 + (n if i % 5 < 3 else i % 5)
            db.cdr(f"S1-{n}", f"2026-06-{d:02d} {(i * 7) % 24:02d}:{i % 60:02d}:00", dur=90, b=b)
            n += 1
    f, = run(db, interconnect_bypass)
    s = f.evidence["summary"]
    assert s["suspicious_days"] == 4 and len(f.affected_ids) == 120 and s["avg_signal_score"] >= 3


def test_simbox_outbound_telemarketing_line_not_flagged():
    db = DB()
    n = 0
    for d in (3, 4, 5, 6):
        for i in range(80):                                          # 80 unique numbers a day, but office hours only ...
            db.cdr(f"TM-{n}", f"2026-06-{d:02d} {8 + i % 10:02d}:{i % 60:02d}:00", dur=40, b=23177000000 + n)
            n += 1
        for i in range(20):                                          # ... and normal SMS / data use
            db.cdr(f"TMX-{d}-{i}", f"2026-06-{d:02d} 12:{i:02d}:00", ev="sms" if i % 2 else "data", b=None, mb=5.0)
    assert run(db, interconnect_bypass) == []          # score 2 of 4 (unique ratio + distinct): below the bar


# ---------------------------------------------------------------- float mismatch
def float_db(topup_usd=100.0, day="2026-06-05"):
    db = DB()
    db.ins("agent_float_ledger", ("E1", "A1", f"{day} 06:00:00", "float_topup", "FT1", topup_usd, 0.0))
    db.ins("agent_float_ledger", ("E9", "A1", "2026-06-25 10:00:00", "cash_in", "T1", -5.0, 0.0))   # later activity: sets 'as of'
    return db


def test_float_short_deposit_flagged():
    db = float_db(); db.ins("bank_ledger", ("BK1", "2026-06-05", "FT1", "A1", 60.0, "USD", "T"))
    f, = run(db, float_mismatch)
    assert f.estimated_loss_usd == pytest.approx(40.0) and f.affected_ids == ["FT1"]


def test_float_missing_deposit_flagged_with_higher_confidence():
    f, = run(float_db(), float_mismatch)
    assert f.estimated_loss_usd == pytest.approx(100.0) and f.confidence == 0.95


def test_float_timing_fx_jitter_and_lost_narrative_are_noise():
    db = float_db()
    db.ins("bank_ledger", ("BK1", "2026-06-06", "FT1", "A1", 100 * 200 * 1.002, "LRD", "T"))        # T+1, LRD, 0.2% jitter
    db.ins("agent_float_ledger", ("E2", "A2", "2026-06-05 06:00:00", "float_topup", "FT2", 50.0, 0.0))
    db.ins("bank_ledger", ("BK2", "2026-06-05", None, "A2", 50.0, "USD", "T"))                    # narrative missing, amount matches
    assert run(db, float_mismatch) == []


def test_float_null_ref_other_agent_does_not_hide_a_missing_deposit():
    db = float_db(); db.ins("bank_ledger", ("BK1", "2026-06-05", None, "A9", 100.0, "USD", "T"))
    assert len(run(db, float_mismatch)) == 1


def test_float_recent_topup_still_settling_ignored():
    assert run(float_db(day="2026-06-24"), float_mismatch) == []


# ---------------------------------------------------------------- commission abuse
def txn(db, tid, wallet, ts, typ="cash_in", agent="A1", usd=5.0, status="completed", comm=0.05):
    db.ins("momo_transactions", (tid, ts, typ, wallet, "WA1", agent, usd, "USD", 0.0, comm, status))


def test_split_transactions_flagged_with_loss_vs_unsplit():
    db = DB()
    for day in (5, 6):                                                      # the agent does it on two days
        for i in range(12):
            txn(db, f"T{day}-{i}", "W1", f"2026-06-0{day} 10:{i:02d}:00")
    f, = run(db, commission_abuse)
    assert f.evidence["summary"]["pattern"] == "split_transactions" and len(f.affected_ids) == 24
    assert f.estimated_loss_usd == pytest.approx(2 * (12 * 0.05 - 0.3))    # per day 0.6 paid, 0.5% of $60 = 0.30 earned


def test_split_spread_over_hours_still_flagged_but_one_off_is_not():
    db = DB()
    for day in (5, 6):
        for i in range(7):                                                  # 7 parts, 50 minutes apart
            txn(db, f"T{day}-{i}", "W1", f"2026-06-0{day} {9 + i * 50 // 60:02d}:{i * 50 % 60:02d}:00", usd=6.0)
    for i in range(7):                                                      # another agent: a single batch only
        txn(db, f"U{i}", "W2", f"2026-06-05 1{i}:00:00", agent="A2", usd=6.0)
    f, = run(db, commission_abuse)
    assert f.evidence["summary"]["agent_id"] == "A1" and f.evidence["summary"]["batches"] == 2


def test_busy_agent_with_regular_customers_not_flagged():
    db = DB()
    for day in range(1, 8):
        for w in range(10):                                                 # 10 regulars, 3 cash-ins each per day
            for k in range(3):
                txn(db, f"T{day}-{w}-{k}", f"W{w}", f"2026-06-0{day} {9 + k * 3}:{w:02d}:00", usd=6.0)
    assert run(db, commission_abuse) == []


def test_busy_agent_with_many_customers_not_flagged():
    db = DB()
    for i in range(60):
        txn(db, f"T{i}", f"W{i}", f"2026-06-05 10:{i % 60:02d}:00")
    assert run(db, commission_abuse) == []


def test_split_ignores_failed_and_duplicate_rows():
    db = DB()
    for day in (5, 6):
        for i in range(4):
            txn(db, f"T{day}-{i}", "W1", f"2026-06-0{day} 10:{i:02d}:00")
            txn(db, f"T{day}-{i}", "W1", f"2026-06-0{day} 10:{i:02d}:00")   # callback retry duplicate
        for i in range(4, 12):
            txn(db, f"T{day}-{i}", "W1", f"2026-06-0{day} 10:{i:02d}:00", status="failed", comm=0.0)
    assert run(db, commission_abuse) == []                                # only 4 distinct completed cash-ins a day


def test_circular_self_dealing_flagged_but_single_round_trip_is_not():
    db = DB()
    for w in ("P1", "P2"):
        for k in range(6):
            txn(db, f"I{w}{k}", w, f"2026-06-0{k + 1} 09:00:00", usd=40.0 + k)
            txn(db, f"O{w}{k}", w, f"2026-06-0{k + 1} 09:30:00", typ="cash_out", usd=40.0 + k)
    txn(db, "LI", "W9", "2026-06-05 09:00:00", usd=20.0); txn(db, "LO", "W9", "2026-06-05 09:20:00", typ="cash_out", usd=20.0)   # one honest round trip
    f, = run(db, commission_abuse)
    s = f.evidence["summary"]
    assert s["pattern"] == "circular_self_dealing" and s["wallets"] == 2 and s["round_trips"] == 12
    assert len(f.affected_ids) == 24 and f.estimated_loss_usd == pytest.approx(24 * 0.05)


def test_cash_out_next_day_is_not_circular():
    db = DB()
    for w in ("P1", "P2"):
        for k in range(6):
            txn(db, f"I{w}{k}", w, f"2026-06-0{k + 1} 09:00:00", usd=40.0)
            txn(db, f"O{w}{k}", w, f"2026-06-0{k + 2} 09:00:00", typ="cash_out", usd=40.0)   # 24h later: saving, not cycling
    assert run(db, commission_abuse) == []


# ---------------------------------------------------------------- reconciliation, runner, rules
def test_recon_counts_per_stage_and_pending_flag(tmp_path):
    db = DB(); db.marker()
    db.cdr("C1", D5); db.bill("C1"); db.ded("C1", 0.06)
    db.cdr("C2", D5)                                                       # never billed
    db.cdr("C3", "2026-06-19 10:00:00")                                    # pending (inside lag window)
    daily, gaps = run_recon(db.con)
    day = gaps[gaps["day"] == "2026-06-05"].iloc[0]
    assert (day["mediation_records"], day["rating_records"], day["billing_records"]) == (2, 1, 1)
    assert day["lost_records_mediation_to_rating"] == 1 and not day["pending"]
    assert gaps[gaps["day"] == "2026-06-19"].iloc[0]["pending"]
    head = write_summary(daily, gaps, tmp_path)
    assert head["lost_records_mediation_to_rating"] == 1 and head["pending_records_not_yet_rated"] == 1
    assert (tmp_path / "recon_summary.md").exists() and (tmp_path / "recon_daily.csv").exists()
    assert db.con.execute("SELECT count(*) FROM recon_gaps").fetchone()[0] == len(gaps)


def test_runner_writes_findings_table_and_json(tmp_path):
    db = DB(); db.marker()
    for i in range(30):
        db.cdr(f"C{i}", D5, file="BAD")
    res = detect_all(db.con)
    assert set(res) == {"unbilled_usage", "misrating", "prepaid_mismatch", "interconnect_bypass", "float_mismatch", "commission_abuse"}
    df = save_findings(db.con, res, tmp_path)
    assert len(df) == 1 and df.iloc[0]["id"] == "F-U-0001"
    rows = json.loads((tmp_path / "findings.json").read_text())
    assert rows[0]["affected_ids"] and rows[0]["evidence"]["queries"]
    assert db.con.execute("SELECT n_affected FROM findings").fetchone()[0] == 30


def test_detectors_never_touch_ground_truth():
    src = Path(__file__).resolve().parents[1] / "src" / "leakguard"
    for folder in ("detectors", "recon"):
        for f in (src / folder).glob("*.py"):
            assert "ground_truth" not in f.read_text().lower().replace("ground truth", ""), f
