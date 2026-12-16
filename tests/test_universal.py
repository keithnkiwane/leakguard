"""Universal engine: core rule kinds on hand-made ledgers + every industry pack on its SYNTHETIC data."""
from datetime import date

import pandas as pd
import pytest

from leakguard.universal.core import RULE_KINDS, Rule, connect, detect, run_pack
from leakguard.universal.packs import PACKS, UNIVERSAL_PACKS

D = pd.Timestamp


def ledger(events, charges, settlements=(), agreements=None):
    agreements = agreements or [("A1", "X", "fee", "per_unit", 10.0), ("A2", "X", "fx", "pct_of_value", 0.01),
                                ("A3", "X", "mat", "cost_plus", 0.1), ("A4", "X", "conc", "pct_of_value", 0.1)]
    return {
        "agreements": pd.DataFrame(agreements, columns=["agreement_id", "counterparty", "item", "basis", "rate"]),
        "events": pd.DataFrame(events, columns=["event_id", "ts", "counterparty", "item", "qty", "value", "source"]),
        "charges": pd.DataFrame(charges, columns=["charge_id", "event_id", "counterparty", "item", "ts", "due_ts", "amount", "status", "approved_by"]).astype({"approved_by": object}),
        "settlements": pd.DataFrame(list(settlements), columns=["settlement_id", "charge_id", "ts", "amount"]),
    }


def ids(findings):
    return sorted(i for f in findings for i in f["affected_ids"])


def test_rule_kinds_documented():
    assert set(RULE_KINDS) == {"unbilled", "rate_mismatch", "unapproved_waiver", "uncollected", "share_underreport", "billing_lag", "overbilling"}


def test_unbilled_respects_grace():
    ev = [("E1", D("2026-01-01"), "X", "fee", 2, 0, "system"), ("E2", D("2026-03-28"), "X", "fee", 1, 0, "system"),
          ("E3", D("2026-01-05"), "X", "fee", 1, 0, "system"), ("E9", D("2026-04-01"), "X", "fx", 1, 100, "system")]
    ch = [("C3", "E3", "X", "fee", D("2026-01-06"), D("2026-02-06"), 10.0, "billed", None)]
    con = connect(ledger(ev, ch))
    f = detect(con, [Rule("R", "u", "unbilled", ["fee"], {"grace_days": 10})], "test")
    assert ids(f) == ["E1"] and f[0]["estimated_loss_usd"] == 20.0   # E2 is inside grace, E3 billed


def test_rate_mismatch_cost_plus_and_tolerance():
    ev = [("E1", D("2026-01-01"), "X", "mat", 1, 1000, "system"), ("E2", D("2026-01-01"), "X", "mat", 1, 1000, "system"),
          ("E3", D("2026-01-01"), "X", "fx", 1, 10000, "system")]
    ch = [("C1", "E1", "X", "mat", D("2026-01-02"), D("2026-02-02"), 1000.0, "billed", None),   # markup missed
          ("C2", "E2", "X", "mat", D("2026-01-02"), D("2026-02-02"), 1095.0, "billed", None),   # 0.45% low: tolerated
          ("C3", "E3", "X", "fx", D("2026-01-02"), D("2026-02-02"), 50.0, "billed", None)]      # spread halved
    con = connect(ledger(ev, ch))
    f = detect(con, [Rule("R", "r", "rate_mismatch", ["mat", "fx"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05})], "test")
    assert ids(f) == ["C1", "C3"] and f[0]["estimated_loss_usd"] == 150.0


def test_waiver_needs_approver():
    ev = [("E1", D("2026-01-01"), "X", "fee", 1, 0, "system"), ("E2", D("2026-01-01"), "X", "fee", 1, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-01"), D("2026-01-31"), 10.0, "waived", None),
          ("C2", "E2", "X", "fee", D("2026-01-01"), D("2026-01-31"), 10.0, "waived", "branch.manager")]
    f = detect(connect(ledger(ev, ch)), [Rule("R", "w", "unapproved_waiver", ["fee"])], "test")
    assert ids(f) == ["C1"]


def test_uncollected_partial_and_grace():
    ev = [("E%d" % i, D("2026-01-01"), "X", "fee", 10, 0, "system") for i in range(1, 4)] + [("E9", D("2026-06-30"), "X", "fx", 1, 1, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-01-01"), D("2026-02-01"), 100.0, "billed", None),
          ("C2", "E2", "X", "fee", D("2026-01-01"), D("2026-02-01"), 100.0, "billed", None),
          ("C3", "E3", "X", "fee", D("2026-01-01"), D("2026-06-25"), 100.0, "billed", None)]   # due inside grace
    st = [("S1", "C1", D("2026-02-01"), 40.0), ("S2", "C2", D("2026-02-03"), 99.8)]          # C2 short by 0.2%: tolerated
    f = detect(connect(ledger(ev, ch, st)), [Rule("R", "c", "uncollected", ["fee"], {"grace_days": 15, "tolerance_pct": 0.01})], "test")
    assert ids(f) == ["C1"] and f[0]["estimated_loss_usd"] == 60.0


def test_share_underreport():
    ev = [("M1", D("2026-01-01"), "X", "conc", 1, 100000, "measured"), ("R1", D("2026-01-01"), "X", "conc", 1, 90000, "reported"),
          ("M2", D("2026-02-01"), "X", "conc", 1, 100000, "measured"), ("R2", D("2026-02-01"), "X", "conc", 1, 99000, "reported")]
    f = detect(connect(ledger(ev, [])), [Rule("R", "s", "share_underreport", ["conc"], {"tolerance_pct": 0.02})], "test")
    assert ids(f) == ["R1"] and f[0]["estimated_loss_usd"] == 1000.0


def test_billing_lag():
    ev = [("E1", D("2026-01-01"), "X", "fee", 100, 0, "system"), ("E2", D("2026-01-01"), "X", "fee", 100, 0, "system")]
    ch = [("C1", "E1", "X", "fee", D("2026-04-01"), D("2026-05-01"), 1000.0, "billed", None),
          ("C2", "E2", "X", "fee", D("2026-01-20"), D("2026-02-20"), 1000.0, "billed", None)]
    f = detect(connect(ledger(ev, ch)), [Rule("R", "l", "billing_lag", ["fee"], {"max_days": 30, "annual_cost_of_capital": 0.1})], "test")
    assert ids(f) == ["C1"] and f[0]["estimated_loss_usd"] == round(1000 * 0.1 * 60 / 365, 2)


def test_packs_registered():
    assert set(PACKS) == {"telecom", "banking", "airports", "construction"}
    for mod in UNIVERSAL_PACKS.values():
        assert set(mod.MAPPING) == {"agreements", "events", "charges", "settlements"}
        assert len({r.id for r in mod.RULES}) == len(mod.RULES) >= 4


@pytest.fixture(scope="module", params=sorted(UNIVERSAL_PACKS))
def pack_run(request):
    return request.param, run_pack(UNIVERSAL_PACKS[request.param])


def test_pack_is_deterministic(pack_run):
    name, res = pack_run
    again = run_pack(UNIVERSAL_PACKS[name])
    assert [f["affected_ids"] for f in again["findings"]] == [f["affected_ids"] for f in res["findings"]]
    pd.testing.assert_frame_equal(again["ground_truth"], res["ground_truth"])


def test_pack_quality_on_synthetic(pack_run):
    name, res = pack_run
    for rule_id, m in res["results"].items():
        assert m["incidents"] > 0, rule_id                    # every rule has injected leaks to find
        assert m["precision"] >= 0.7, (rule_id, m["precision"])
        assert m["recall"] >= 0.7, (rule_id, m["recall"])
    true = sum(m["true_loss_usd"] for m in res["results"].values())
    caught = sum(m["true_loss_usd"] * m["caught_loss_pct"] for m in res["results"].values())
    assert caught / true >= 0.8   # small samples: one large leak inside a grace window moves this a lot


def test_findings_have_evidence(pack_run):
    _, res = pack_run
    for f in res["findings"]:
        assert f["affected_ids"] and f["evidence"]["sql"].lstrip().upper().startswith(("SELECT", "WITH"))
        assert f["estimated_loss_usd"] > 0
