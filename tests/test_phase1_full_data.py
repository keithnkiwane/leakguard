"""Checks on the full generated dataset (make data). Skipped when data/leakguard.duckdb is absent. SYNTHETIC data."""
import duckdb
import pandas as pd
import pytest

from leakguard.config import ROOT, load_config

from test_phase1_generator import assert_rates, missing_refs

DB = ROOT / "data" / "leakguard.duckdb"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run 'make data' first")


@pytest.fixture(scope="module")
def con():
    return duckdb.connect(str(DB), read_only=True)


@pytest.fixture(scope="module")
def gt():
    return pd.read_csv(ROOT / "data" / "ground_truth.csv")


def q(con, sql):
    return con.execute(sql).fetchone()[0]


def test_full_row_counts(con):
    assert q(con, "SELECT count(*) FROM subscribers") == 50000
    assert 1_800_000 < q(con, "SELECT count(*) FROM cdrs") < 3_500_000
    assert 90 <= q(con, "SELECT count(DISTINCT CAST(start_ts AS DATE)) FROM cdrs") <= 91
    assert 250_000 < q(con, "SELECT count(*) FROM momo_transactions") < 450_000
    assert 50_000 < q(con, "SELECT count(*) FROM payments") < 200_000


def test_full_ground_truth_refs_exist(con, gt):
    res = missing_refs(con, gt)
    assert all(v == 0 for v in res.values()), res


def test_full_leak_rates(con, gt):
    assert_rates(load_config(), con, gt)


def test_full_noise_present(con, gt):
    assert q(con, "SELECT count(*) FROM cdrs") > q(con, "SELECT count(DISTINCT cdr_id) FROM cdrs")
    assert q(con, "SELECT count(*) FROM payments") > q(con, "SELECT count(DISTINCT payment_id) FROM payments")
    assert q(con, "SELECT count(*) FROM momo_transactions") > q(con, "SELECT count(DISTINCT txn_id) FROM momo_transactions")
    assert q(con, "SELECT count(*) FROM bank_ledger WHERE ref_id IS NULL") > 0
    assert q(con, "SELECT count(*) FROM bank_ledger b JOIN agent_float_ledger f ON f.ref_id=b.ref_id WHERE b.value_date > CAST(f.ts AS DATE)") > 0  # T+1 timing
    assert q(con, "SELECT count(*) FROM billing_records WHERE currency='LRD' AND fx_rate IS NULL") > 0
    # legit heavy callers: many calls, few unique numbers (must not look like SIM-box)
    assert q(con, "SELECT count(*) FROM (SELECT sub_id FROM cdrs WHERE event_type='voice' GROUP BY sub_id HAVING count(*) > 600 AND count(DISTINCT b_number) < 10)") > 0


def test_full_loss_totals_positive(gt):
    assert (gt.groupby("leak_type")["true_loss_usd"].sum() > 0).all()
