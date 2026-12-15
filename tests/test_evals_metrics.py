"""Phase 4: metric functions on small hand-made cases (no dataset needed)."""
import json

import pandas as pd
import pytest

from evals.agent_eval import actionable, mechanism_ok
from evals.chart import recall_svg
from evals.metrics import score
from leakguard.agent.investigate import OWNER


def gt(rows):
    return pd.DataFrame([{"affected_ids": ";".join(ids), "true_loss_usd": loss} for ids, loss in rows])


def test_perfect_detection():
    m = score(gt([(["a", "b"], 10.0)]), [{"affected_ids": ["a", "b"], "estimated_loss_usd": 10.0}], universe=100)
    assert m["precision"] == 1 and m["recall"] == 1 and m["fpr"] == 0
    assert m["est_loss_tp_pct"] == 1 and m["caught_loss_pct"] == 1


def test_partial_and_false_positive():
    truth = gt([(["a", "b", "c", "d"], 8.0), (["e"], 2.0)])
    findings = [{"affected_ids": ["a", "b"], "estimated_loss_usd": 4.0},          # TP finding, half of incident 1
                {"affected_ids": ["x", "y", "z"], "estimated_loss_usd": 5.0}]     # pure false positive
    m = score(truth, findings, universe=105)
    assert m["precision"] == pytest.approx(2 / 5)
    assert m["recall"] == pytest.approx(2 / 5)
    assert m["fpr"] == pytest.approx(3 / 100)
    assert m["tp_findings"] == 1
    assert m["est_loss_tp_pct"] == pytest.approx(4 / 10)
    assert m["caught_loss_pct"] == pytest.approx(4 / 10)        # 8 x 2/4 caught, incident 2 missed


def test_tp_overlap_threshold():
    truth = gt([(["a"], 1.0)])
    m = score(truth, [{"affected_ids": ["a", "x", "y"], "estimated_loss_usd": 1.0}], universe=10)
    assert m["tp_findings"] == 0                                 # only 1 of 3 ids is real -> not a TP finding
    assert m["recall"] == 1 and m["caught_loss_pct"] == 1


def test_no_findings_and_no_truth():
    m = score(gt([(["a"], 3.0)]), [], universe=10)
    assert m["precision"] is None and m["recall"] == 0 and m["caught_loss_pct"] == 0
    m = score(pd.DataFrame(columns=["affected_ids", "true_loss_usd"]), [], universe=10)
    assert m["recall"] is None and m["true_loss_usd"] == 0


def ticket(**kw):
    t = {"leak_type": "misrating", "title": "", "root_cause": "", "owner_team": OWNER["misrating"],
         "steps_json": json.dumps(["Check the plan in CRM now", "Fix the rate table entry", "Re-rate all affected records"]),
         "estimated_loss_usd": 3.0, "estimated_recovery_usd": 1.5, "evidence_refs_json": json.dumps({"sample_ids": ["B1"]})}
    t.update(kw)
    return t


def test_mechanism_misrating_rate_table_vs_wrong_plan():
    g = {"leak_type": "misrating", "primary_entity": "S1",
         "notes": "Rated at 0.980x the PO_STD plan rate (rate-table error); under-rated (revenue lost)."}
    good = ticket(root_cause="S1 rated on the correct plan at a wrong rate (rate-table error). Result: under-rated.")
    bad = ticket(root_cause="Rates match another tariff exactly: a plan change. Result: under-rated.")
    assert mechanism_ok(g, good) and not mechanism_ok(g, bad)
    assert not mechanism_ok(None, good)


def test_mechanism_prepaid_ratio_tolerance():
    g = {"leak_type": "prepaid_mismatch", "primary_entity": "S1",
         "notes": "OCS deducted at 0.97x the rated amount; under-deduction."}
    assert mechanism_ok(g, ticket(leak_type="prepaid_mismatch", root_cause="reduced by about 0.98x; under-deduction"))
    assert not mechanism_ok(g, ticket(leak_type="prepaid_mismatch", root_cause="reduced by about 1.10x; under-deduction"))


def test_actionable_rubric():
    g = {"leak_type": "misrating", "primary_entity": "S1"}
    ok = actionable(g, ticket(title="Subscriber S1 misrated"))
    assert ok["all"]
    assert not actionable(g, ticket(title="Subscriber S1", owner_team="Somebody else"))["owner_team"]
    assert not actionable(g, ticket(title="Subscriber S1", steps_json=json.dumps(["Fix it"])))["steps"]
    assert not actionable(g, ticket(title="no entity named"))["evidence"]


def test_chart_writes_svg(tmp_path):
    m = {"recall": 0.5}
    res = {"d": {"baseline": {"misrating": m}, "leakguard": {"misrating": {"recall": 1.0}}}}
    p = tmp_path / "c.svg"
    recall_svg(res, ["misrating"], p)
    text = p.read_text()
    assert text.startswith("<svg") and "misrating" in text
