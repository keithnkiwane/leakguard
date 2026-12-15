"""Phase 1 tests on a small run (config/small.toml). All data is SYNTHETIC."""
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from leakguard.common import n_from_rate
from leakguard.config import ROOT, load_config, with_seed
from leakguard.datagen import generate

ID_COL = {"cdr": ("cdrs", "cdr_id"), "bill": ("billing_records", "bill_id"), "deduction": ("prepaid_deductions", "deduction_id"),
          "txn": ("momo_transactions", "txn_id"), "topup": ("agent_float_ledger", "ref_id")}
PRIMARY = {"unbilled_usage": ("cdrs", "mediation_file"), "misrating": ("subscribers", "sub_id"),
           "prepaid_mismatch": ("subscribers", "sub_id"), "interconnect_bypass": ("subscribers", "sub_id"),
           "float_mismatch": ("agents", "agent_id"), "commission_abuse": ("agents", "agent_id")}
LEAK_TYPES = set(PRIMARY)


def missing_refs(con, gt: pd.DataFrame) -> dict:
    """How many ground-truth ids / primary entities do NOT exist in the data tables (must be 0)."""
    ex = gt.assign(id=gt["affected_ids"].str.split(";")).explode("id")[["leak_type", "entity_type", "id"]]
    gt_ids, gt_primary = ex, gt[["leak_type", "primary_entity"]]     # DuckDB replacement scans read these locals
    out = {}
    for et, (tbl, col) in ID_COL.items():
        out[et] = con.execute(f"SELECT count(*) FROM gt_ids g WHERE g.entity_type=? AND NOT EXISTS (SELECT 1 FROM {tbl} x WHERE x.{col}=g.id)", [et]).fetchone()[0]
    for lt, (tbl, col) in PRIMARY.items():
        out["primary_" + lt] = con.execute(f"SELECT count(*) FROM gt_primary g WHERE g.leak_type=? AND NOT EXISTS (SELECT 1 FROM {tbl} x WHERE x.{col}=g.primary_entity)", [lt]).fetchone()[0]
    return out


def expected_counts(cfg, con) -> dict:
    L = cfg["leaks"]
    q = lambda s: con.execute(s).fetchone()[0]
    return {
        "unbilled_usage": n_from_rate(L["unbilled"]["file_drop_rate"], q("SELECT count(DISTINCT mediation_file) FROM cdrs")),
        "misrating": n_from_rate(L["misrating"]["sub_rate"], q("SELECT count(*) FROM subscribers")),
        "prepaid_mismatch": n_from_rate(L["prepaid_mismatch"]["sub_rate"], q("SELECT count(*) FROM subscribers WHERE sub_type='prepaid'")),
        "interconnect_bypass": n_from_rate(L["interconnect_bypass"]["sim_rate"], q("SELECT count(*) FROM subscribers")),
        "float_mismatch": n_from_rate(L["float_mismatch"]["topup_rate"], q("SELECT count(*) FROM agent_float_ledger WHERE entry_type='float_topup'")),
        "commission_abuse": n_from_rate(L["commission_abuse"]["split_agent_rate"], q("SELECT count(*) FROM agents"))
        + n_from_rate(L["commission_abuse"]["circular_agent_rate"], q("SELECT count(*) FROM agents")),
    }


def assert_rates(cfg, con, gt):
    got = gt["leak_type"].value_counts().to_dict()
    for lt, exp in expected_counts(cfg, con).items():
        assert abs(got.get(lt, 0) - exp) <= max(1, 0.1 * exp), (lt, got.get(lt, 0), exp)


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "config" / "small.toml")


@pytest.fixture(scope="module")
def tables(cfg):
    return generate(cfg)


@pytest.fixture(scope="module")
def con(tables):
    c = duckdb.connect()
    for k, v in tables.items():
        c.register(k, v)
    return c


def test_reproducible_same_seed(cfg, tables):
    again = generate(cfg)
    assert tables.keys() == again.keys()
    for k in tables:
        assert tables[k].to_csv(index=False) == again[k].to_csv(index=False), f"{k} differs between runs"


def test_different_seed_differs(cfg, tables):
    other = generate(with_seed(cfg, cfg["general"]["seed"] + 1))
    assert other["cdrs"].to_csv(index=False) != tables["cdrs"].to_csv(index=False)
    assert other["ground_truth"]["affected_ids"].tolist() != tables["ground_truth"]["affected_ids"].tolist()


def test_row_counts_in_expected_ranges(cfg, tables):
    g, u = cfg["general"], cfg["usage"]
    nominal = g["subscribers"] * g["days"] * u["cdrs_per_sub_day"]
    assert len(tables["subscribers"]) == g["subscribers"]
    assert len(tables["agents"]) == g["agents"]
    assert 0.6 * nominal < len(tables["cdrs"]) < 2.0 * nominal
    uniq = tables["cdrs"]["cdr_id"].nunique()
    assert 0.85 * uniq < len(tables["billing_records"]) <= uniq          # a few unbilled / still pending
    assert 0 < len(tables["prepaid_deductions"]) < len(tables["billing_records"]) + 1
    for t in ("payments", "momo_transactions", "agent_float_ledger", "bank_ledger"):
        assert len(tables[t]) > 0
    assert len(tables["exchange_rates"]) >= g["days"]
    assert len(tables["rate_plans"]) == 15


def test_ground_truth_points_to_real_records(con, tables):
    gt = tables["ground_truth"]
    assert set(gt["leak_type"]) == LEAK_TYPES                              # every leak type was injected
    assert (gt["n_affected"] == gt["affected_ids"].str.count(";") + 1).all()
    assert (gt["true_loss_usd"] > 0).all()
    assert gt["leak_id"].is_unique
    assert all(v == 0 for v in missing_refs(con, gt).values()), missing_refs(con, gt)


def test_leak_records_are_disjoint(tables):
    gt = tables["ground_truth"]
    ex = gt.assign(id=gt["affected_ids"].str.split(";")).explode("id")
    assert not ex.duplicated(["entity_type", "id"]).any()


def test_leak_rates_match_config(cfg, con, tables):
    assert_rates(cfg, con, tables["ground_truth"])


def test_messiness_present(tables):
    cdrs, bills = tables["cdrs"], tables["billing_records"]
    assert cdrs["cdr_id"].duplicated().sum() > 0                                       # mediation duplicates
    late = (cdrs["ingested_ts"] - cdrs["start_ts"]).dt.total_seconds() > 86400
    assert late.sum() > 0                                                               # late-arriving CDRs
    assert cdrs["b_number"].isna().sum() > 0                                            # nulls
    assert bills.loc[bills["currency"] == "LRD", "fx_rate"].isna().sum() > 0           # null fx on LRD rows
    assert set(bills["currency"]) == {"USD", "LRD"}                                     # mixed currency
    assert tables["prepaid_deductions"]["balance_bucket"].isna().sum() > 0
    assert (tables["momo_transactions"]["status"] == "failed").sum() > 0


def test_noise_is_not_recorded_as_leak(tables):
    """Duplicates and late CDRs are normal noise: they must stay out of the ground truth."""
    gt = tables["ground_truth"]
    leak_cdrs = set(";".join(gt.loc[gt["entity_type"] == "cdr", "affected_ids"]).split(";"))
    cdrs = tables["cdrs"]
    dup_ids = set(cdrs.loc[cdrs["cdr_id"].duplicated(), "cdr_id"])
    assert len(dup_ids - leak_cdrs) > 0.75 * len(dup_ids)
    late_ids = set(cdrs.loc[(cdrs["ingested_ts"] - cdrs["start_ts"]).dt.total_seconds() > 86400, "cdr_id"])
    assert len(late_ids - leak_cdrs) > 0.75 * len(late_ids)
