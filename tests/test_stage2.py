"""Stage 2: evaluation story and rule changes. All data SYNTHETIC."""
import csv
import io
import json
import math
import re
from pathlib import Path

import pandas as pd
import pytest

from leakguard.universal.core import (Rule, connect, detect, disputed_report, resolve_as_of, with_overbilling)
from leakguard.universal.packs import PACKS, telecom
from leakguard.universal.service import SAMPLE_DIR, analyze, schema
from leakguard.universal.stats import MINUTES_PER_RECORD, from_rule_metrics, wilson, workload
from leakguard.universal.web import handle

ROOT = Path(__file__).resolve().parents[1]
D = pd.Timestamp
PACK_NAMES = ["telecom", "banking", "airports", "construction"]


def ledger(events, charges, settlements=(), approvers=None, agreements=None):
    """charges rows: (charge_id, event_id, counterparty, item, ts, due_ts, amount, status, approved_by[, approved_at, beneficiary])"""
    agreements = agreements or [("A1", "X", "fee", "per_unit", 10.0), ("A2", "Y", "fee", "per_unit", 10.0)]
    cols = ["charge_id", "event_id", "counterparty", "item", "ts", "due_ts", "amount", "status", "approved_by"]
    width = max((len(c) for c in charges), default=9)
    if width > 9:
        cols += ["approved_at", "beneficiary"][: width - 9]
    rows = [tuple(c) + (None,) * (len(cols) - len(c)) for c in charges]
    t = {
        "agreements": pd.DataFrame(agreements, columns=["agreement_id", "counterparty", "item", "basis", "rate"]),
        "events": pd.DataFrame(events, columns=["event_id", "ts", "counterparty", "item", "qty", "value", "source"]),
        "charges": pd.DataFrame(rows, columns=cols).astype({"approved_by": object}),
        "settlements": pd.DataFrame(list(settlements), columns=["settlement_id", "charge_id", "ts", "amount"]),
    }
    if approvers is not None:
        t["approvers"] = pd.DataFrame({"approver_id": list(approvers)})
    return t


def ids(findings):
    return sorted(i for f in findings for i in f["affected_ids"])


def call(method, url, body=b"", ctype=None):
    headers = {"Content-Type": ctype} if ctype else {}
    status, content_type, data, _ = handle(method, url, headers, body, "https://example.test")
    return status, content_type, data


UNBILLED = Rule("R", "u", "unbilled", ["fee"], {"grace_days": 5})
WAIVER = Rule("W", "w", "unapproved_waiver", ["fee"])
RATE = Rule("M", "m", "rate_mismatch", ["fee"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05})
UNCOLL = Rule("U", "n", "uncollected", ["fee"], {"grace_days": 5, "tolerance_pct": 0.01})


# ---------- unbilled: void / reversed / cancelled do not count as billed ----------
@pytest.mark.parametrize("status", ["void", "reversed", "cancelled", "VOID"])
def test_void_reversed_cancelled_charge_does_not_count_as_billed(status):
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-02"), D("2026-02-02"), 10.0, status, None)]
    f = detect(connect(ledger(ev, ch)), [UNBILLED], "t", "2026-02-01")
    assert ids(f) == ["E1"]


@pytest.mark.parametrize("status", ["billed", "waived", "disputed"])
def test_valid_charge_status_counts_as_billed(status):
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-02"), D("2026-02-02"), 10.0, status, "ops.manager")]
    assert detect(connect(ledger(ev, ch)), [UNBILLED], "t", "2026-02-01") == []


def test_voided_then_rebilled_is_not_unbilled():
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-02"), D("2026-02-02"), 10.0, "void", None),
          ("C1-R", "E1", "X", "fee", D("2026-01-03"), D("2026-02-03"), 10.0, "billed", None)]
    assert detect(connect(ledger(ev, ch)), [UNBILLED], "t", "2026-02-01") == []


# ---------- waiver approval validation ----------
def waiver_ids(charges, approvers=None, events=None):
    events = events or [(c[1], D("2026-01-10"), c[2], "fee", 1, 0, "system") for c in charges]
    return ids(detect(connect(ledger(events, charges, approvers=approvers)), [WAIVER], "t", "2026-02-01"))


def test_waiver_approver_must_be_in_approvers_list():
    ch = [("C1", "E1", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "temp.contractor", D("2026-01-12"), "X"),
          ("C2", "E2", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "ops.manager", D("2026-01-12"), "X")]
    assert waiver_ids(ch, approvers=["ops.manager", "billing.supervisor"]) == ["C1"]
    assert waiver_ids(ch) == []          # no list given: list check is skipped (backward compatible)


def test_waiver_approval_before_usage_is_invalid():
    ch = [("C1", "E1", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "ops.manager", D("2026-01-05"), "X"),
          ("C2", "E2", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "ops.manager", D("2026-01-10"), "X")]
    assert waiver_ids(ch, approvers=["ops.manager"]) == ["C1"]


def test_waiver_self_approval_is_invalid():
    ch = [("C1", "E1", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "X", D("2026-01-12"), None),          # beneficiary = counterparty
          ("C2", "E2", "Y", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "Z", D("2026-01-12"), "Z"),           # explicit beneficiary
          ("C3", "E3", "Y", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", "ops.manager", D("2026-01-12"), "Y")]
    assert waiver_ids(ch) == ["C1", "C2"]


def test_waiver_without_approver_still_flagged_and_reason_recorded():
    ch = [("C1", "E1", "X", "fee", D("2026-01-11"), D("2026-02-10"), 10.0, "waived", None)]
    f = detect(connect(ledger([(c[1], D("2026-01-10"), c[2], "fee", 1, 0, "system") for c in ch], ch)), [WAIVER], "t", "2026-02-01")
    assert ids(f) == ["C1"]


# ---------- as_of ----------
def test_as_of_controls_grace_period():
    ev = [("E1", D("2026-01-20"), "X", "fee", 1, 0, "system")]
    con = connect(ledger(ev, []))
    assert detect(con, [UNBILLED], "t", "2026-01-22") == []       # still inside 5-day grace
    assert ids(detect(con, [UNBILLED], "t", "2026-01-30")) == ["E1"]


def test_resolve_as_of_prefers_explicit_value_then_latest_date():
    ev = [("E1", D("2026-01-20"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-25"), D("2026-02-25"), 10.0, "billed", None)]
    con = connect(ledger(ev, ch))
    assert resolve_as_of(con, "2026-03-15") == "2026-03-15"
    assert resolve_as_of(con) == "2026-01-25"   # latest event/charge/settlement date; due dates are not events


def test_samples_use_fixed_pack_as_of():
    for n in PACK_NAMES:
        o = analyze(n, sample=True)
        assert o["as_of"] == PACKS[n].AS_OF and "config" in o["as_of_source"]


def test_api_accepts_as_of_and_rejects_bad_dates():
    s, _, d = call("GET", "/api/analyze?pack=telecom&sample=1&as_of=2026-06-30")
    o = json.loads(d)
    assert s == 200 and o["as_of"] == "2026-06-30" and o["as_of_source"] == "request"
    s, _, d = call("GET", "/api/analyze?pack=telecom&sample=1&as_of=not-a-date")
    assert s == 400 and "as_of" in json.loads(d)["error"]
    s, _, d = call("POST", "/api/analyze", json.dumps({"pack": "telecom", "sample": True, "as_of": "2026-05-31"}).encode(), "application/json")
    assert s == 200 and json.loads(d)["as_of"] == "2026-05-31"


# ---------- disputed ----------
def test_disputed_charge_excluded_from_uncollected_and_reported():
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system"), ("E2", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-02"), D("2026-01-10"), 10.0, "disputed", None),
          ("C2", "E2", "X", "fee", D("2026-01-02"), D("2026-01-10"), 10.0, "billed", None)]
    con = connect(ledger(ev, ch))
    assert ids(detect(con, [UNCOLL], "t", "2026-02-01")) == ["C2"]
    rep = disputed_report(con, [UNCOLL], "2026-02-01")
    assert rep["count"] == 1 and rep["items"][0]["id"] == "C1"


def test_sample_output_reports_disputed_separately():
    o = analyze("telecom", sample=True)
    assert o["disputed"]["count"] >= 1
    disputed_ids = {x["id"] for x in o["disputed"]["items"]}
    uncollected = {i for f in o["findings"] if f["kind"] == "uncollected" for i in f["affected_ids"]}
    assert not disputed_ids & uncollected


# ---------- overbilling ----------
def test_overcharge_flagged_as_overbilling_risk_not_recovery():
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system"), ("E2", D("2026-01-01"), "X", "fee", 1, 0, "system"),
          ("E3", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-02"), D("2026-02-02"), 12.0, "billed", None),    # overcharged
          ("C2", "E2", "X", "fee", D("2026-01-02"), D("2026-02-02"), 8.0, "billed", None),     # undercharged
          ("C3", "E3", "X", "fee", D("2026-01-02"), D("2026-02-02"), 10.05, "billed", None)]   # within tolerance
    f = detect(connect(ledger(ev, ch)), with_overbilling([RATE]), "t", "2026-02-01")
    over = [x for x in f if x["kind"] == "overbilling"]
    under = [x for x in f if x["kind"] == "rate_mismatch"]
    assert ids(over) == ["C1"] and ids(under) == ["C2"]
    assert over[0]["category"] == "overbilling_risk" and under[0]["category"] == "recoverable"
    assert over[0]["rule_id"] == "M-OVER"


def test_totals_exclude_overbilling_risk():
    o = analyze("telecom", sample=True)
    rec = [f for f in o["findings"] if f["category"] == "recoverable"]
    assert o["total_findings"] == len(rec)
    assert o["total_estimated_loss_usd"] == pytest.approx(sum(f["estimated_loss_usd"] for f in rec), abs=0.01)
    assert o["overbilling_risk"]["findings"] == sum(1 for f in o["findings"] if f["category"] == "overbilling_risk") > 0
    assert all(f["kind"] == "overbilling" for f in o["findings"] if f["category"] == "overbilling_risk")


# ---------- tolerances, thresholds, sweep ----------
def test_thresholds_printed_and_tolerance_override():
    o = analyze("telecom", sample=True)
    assert o["thresholds"]["TEL-02"]["tolerance_pct"] == 0.01
    s, _, d = call("GET", "/api/analyze?pack=telecom&sample=1&tolerance_pct=0.05")
    o2 = json.loads(d)
    assert s == 200 and o2["thresholds"]["TEL-02"]["tolerance_pct"] == 0.05 and o2["tolerance_override_pct"] == 0.05
    s, _, _ = call("GET", "/api/analyze?pack=telecom&sample=1&tolerance_pct=1.5")
    assert s == 400


def test_tolerance_sweep_shows_tradeoff():
    sw = analyze("telecom", sample=True)["tolerance_sweep"]
    rows = sw["TEL-02"]
    tols = [r["tolerance_pct"] for r in rows]
    assert tols == sorted(tols) and any(r["configured"] for r in rows)
    fps = [r["false_positive_records"] for r in rows]
    assert fps == sorted(fps, reverse=True) and fps[0] > fps[-1]       # looser tolerance, fewer false positives
    assert rows[-1]["recall"] <= rows[0]["recall"]                       # ... at the cost of recall


# ---------- statistics: Wilson, workload ----------
def test_wilson_interval_known_values():
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)
    lo, hi = wilson(10, 10)
    assert lo == pytest.approx(0.7225, abs=1e-3) and hi == pytest.approx(1.0)
    assert wilson(0, 0) == (None, None)
    lo, hi = wilson(0, 20)
    assert lo == 0.0 and 0 < hi < 0.2


def test_workload_definitions():
    w = workload(flagged=100, tp_records=80, true_records=160, minutes=6)
    assert w["precision"] == 0.8 and w["false_positive_records"] == 20
    assert w["alerts_per_true_leak"] == pytest.approx(100 / 160) and w["analyst_hours"] == 10.0
    assert MINUTES_PER_RECORD == 5.0


def test_sample_evaluation_has_incidents_wilson_and_workload():
    o = analyze("telecom", sample=True, minutes_per_record=10)
    for rid, m in o["evaluation"].items():
        lo, hi = m["recall_wilson95"]
        assert m["incidents"] >= 1 and lo <= m["recall"] <= hi
    w = o["workload"]
    assert w["minutes_per_record_assumption"] == 10
    assert w["analyst_hours"] == pytest.approx(w["flagged_records"] * 10 / 60)
    assert w["false_positive_records"] == w["flagged_records"] - w["true_positive_records"]


def test_holdout_baseline_flags_far_more_noise_for_similar_dollars():
    full = json.loads((ROOT / "evals/results.json").read_text())["holdout"]
    lg = from_rule_metrics(list(full["leakguard"].values()))
    bl = from_rule_metrics(list(full["baseline"].values()))
    assert abs(lg["caught_loss_pct"] - bl["caught_loss_pct"]) < 0.02
    assert bl["false_positive_records"] > 100 * lg["false_positive_records"]
    assert lg["precision"] > 0.99 > bl["precision"]


# ---------- realism: carrier IDs; telecom billing rename ----------
def test_interconnect_counterparties_are_carrier_ids():
    d = SAMPLE_DIR / "telecom"
    seen = 0
    for t in ("events", "charges", "agreements"):
        for row in csv.DictReader(open(d / f"{t}.csv")):
            if row["item"] == "interconnect_termination":
                seen += 1
                assert re.fullmatch(r"CARRIER-\d{2}", row["counterparty"]), row["counterparty"]
    assert seen > 0
    o = analyze("telecom", sample=True)
    for f in o["findings"]:
        if f["rule_id"] == "TEL-04":
            assert f["counterparty"].startswith("CARRIER-")


def test_live_telecom_pack_named_telecom_billing_and_links_mobile_money():
    assert telecom.TITLE == "Telecom billing"
    assert analyze("telecom", sample=True)["title"] == "Telecom billing"
    page = (ROOT / "site/packs/telecom.html").read_text()
    assert "Telecom billing" in page and "mobile-money" in page and 'href="/packs/telecom-full"' in page
    assert "Telecom &amp; mobile money" not in (ROOT / "site/index.html").read_text()


# ---------- backward compatible uploads and schema docs ----------
def old_format(pack, table):
    rows = list(csv.reader(io.StringIO((SAMPLE_DIR / pack / f"{table}.csv").read_text())))
    if table == "charges":
        drop = [i for i, c in enumerate(rows[0]) if c in ("approved_at", "beneficiary")]
        rows = [[v for i, v in enumerate(r) if i not in drop] for r in rows]
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()


@pytest.mark.parametrize("pack", PACK_NAMES)
def test_old_format_upload_without_new_columns_still_works(pack, tmp_path):
    files = {t: old_format(pack, t) for t in ("agreements", "events", "charges", "settlements")}
    s, _, d = call("POST", "/api/analyze", json.dumps({"pack": pack, "files": files}).encode(), "application/json")
    o = json.loads(d)
    assert s == 200 and o["total_findings"] > 0 and "as_of" in o
    assert o["rows"].get("approvers", 0) == 0


def test_schema_documents_new_columns_statuses_and_parameters():
    sc = schema("telecom")
    txt = json.dumps(sc)
    for needle in ("approved_at", "beneficiary", "approver_id", "disputed", "void", "as_of", "tolerance_pct", "minutes_per_record"):
        assert needle in txt, needle
    assert "approvers" in sc["optional_tables"]
    charge_cols = {c["name"]: c for c in sc["tables"]["charges"]["columns"]}
    assert charge_cols["approved_at"]["required"] is False and charge_cols["charge_id"]["required"] is True


def test_templates_include_approvers_and_optional_charge_columns():
    for n in PACK_NAMES:
        assert (ROOT / "site/templates" / n / "approvers.csv").exists()
        header = (ROOT / "site/templates" / n / "charges.csv").read_text().splitlines()[0]
        assert "approved_at" in header and "beneficiary" in header


def test_site_evaluation_leads_with_precision_and_workload():
    page = (ROOT / "site/evaluation.html").read_text()
    body = page[page.find("<h1>"):]
    assert body.find("precision and analyst workload") < body.find("all datasets")
    for needle in ("False-positive records", "Alerts per true leak", "Analyst hours", "ASSUMPTION", "Wilson", "Incidents",
                   "dominates the dollar total", "Tolerance sweep"):
        assert needle in page, needle
    ev = json.loads((ROOT / "site/reports/evaluation.json").read_text())
    assert ev["telecom_full_pipeline"]["holdout"]["baseline"]["false_positive_records"] > 0
