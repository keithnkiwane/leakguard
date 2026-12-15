"""Agents and mobile money transactions (cash-in/out via agents, p2p, merchant pay, airtime/bill payments)."""
import numpy as np
import pandas as pd

from ..common import make_ids, to_local
from ..leaks import commission_abuse
from .reference import REGIONS

TYPES = np.array(["cash_in", "cash_out", "p2p", "merchant_pay", "airtime_topup", "bill_payment"], dtype=object)


def build_agents(ctx) -> pd.DataFrame:
    rng = ctx.rng("agents")
    n = ctx.cfg["general"]["agents"]
    busy = rng.random(n) < ctx.cfg["noise"]["busy_agent_rate"]
    return pd.DataFrame({
        "agent_id": np.array([f"A{i + 1:04d}" for i in range(n)], dtype=object),
        "agent_wallet_id": np.array([f"WA{i + 1:04d}" for i in range(n)], dtype=object),
        "region": REGIONS[rng.integers(0, len(REGIONS), n)],
        "settlement_currency": np.where(rng.random(n) < 0.4, "LRD", "USD"),
        "_busy": busy,
    })


def _base_txns(ctx, subs, agents, wallet_idx):
    rng = ctx.rng("momo_base")
    cfg = ctx.cfg
    days = ctx.days
    lam = len(wallet_idx) * cfg["usage"]["momo_txns_per_wallet_day"]
    per_day = rng.poisson(lam * np.where(np.arange(days) % 7 >= 5, 0.9, 1.0))
    tot = int(per_day.sum())
    day = np.repeat(np.arange(days), per_day)
    wmult = rng.lognormal(-0.32, 0.8, len(wallet_idx))
    owner = wallet_idx[rng.choice(len(wallet_idx), tot, p=wmult / wmult.sum())]
    typ = rng.choice(4, tot, p=[0.30, 0.30, 0.25, 0.15])
    ap = np.where(agents["_busy"].to_numpy(), 4.0, 1.0)
    agent = rng.choice(len(agents), tot, p=ap / ap.sum())
    is_cash = typ < 2
    wallets = subs["wallet_id"].to_numpy()
    cp = np.empty(tot, dtype=object)
    cp[is_cash] = agents["agent_wallet_id"].to_numpy()[agent[is_cash]]
    p2p = typ == 2
    cp[p2p] = wallets[wallet_idx[rng.integers(0, len(wallet_idx), p2p.sum())]]
    mer = typ == 3
    cp[mer] = np.array([f"M{i:04d}" for i in rng.integers(1, 201, mer.sum())], dtype=object)
    agent_id = np.full(tot, None, dtype=object)
    agent_id[is_cash] = agents["agent_id"].to_numpy()[agent[is_cash]]
    ts = day * 86400 + rng.integers(6, 22, tot) * 3600 + rng.integers(0, 3600, tot)
    usd = np.round(np.clip(rng.lognormal(np.log(8), 1.0, tot), 0.5, 600), 2)
    return pd.DataFrame({
        "_owner": owner, "_agent": np.where(is_cash, agent, -1), "_type": typ, "_usd": usd, "_ts": ts,
        "_leak": np.full(tot, -1, dtype=np.int32), "_batch": -1, "_batch_total": 0.0,
        "_cp": cp, "_agent_id": agent_id, "_status": (rng.random(tot) < cfg["momo"]["failed_txn_rate"]).astype(int),
    })


def build_txns(ctx, subs, agents, payments):
    """Returns (txns incl. duplicates, payments with momo_txn_id filled)."""
    rng = ctx.rng("momo_final")
    cfg = ctx.cfg
    wallet_idx = np.flatnonzero(subs["_wallet"].to_numpy())
    base = _base_txns(ctx, subs, agents, wallet_idx)
    leak = commission_abuse.gen_txns(ctx, subs, agents, wallet_idx)
    pm = payments[payments["channel"] == "momo"]
    air = pd.DataFrame({
        "_owner": pm["_sub_idx"].to_numpy(), "_agent": -1, "_type": np.where(pm["_prepaid"].to_numpy(), 4, 5),
        "_usd": pm["_usd"].to_numpy(), "_ts": pm["_ts"].to_numpy(), "_leak": np.int32(-1), "_batch": -1, "_batch_total": 0.0,
        "_cp": np.where(pm["_prepaid"].to_numpy(), "MANO_AIRTIME", "MANO_BILLPAY").astype(object),
        "_agent_id": np.full(len(pm), None, dtype=object), "_status": 0, "_payment_id": pm["payment_id"].to_numpy(),
    })
    t = pd.concat([base, leak, air], ignore_index=True)
    t["_leak"] = t["_leak"].astype(np.int32)
    t = t.sort_values("_ts", kind="stable").reset_index(drop=True)
    n = len(t)
    o, ty = t["_owner"].to_numpy(), t["_type"].to_numpy()
    day = (t["_ts"].to_numpy() // 86400)
    lrd = subs["_lrd"].to_numpy()[o]
    fx = ctx.fx[day]
    ok = t["_status"].to_numpy() == 0
    cash = ty < 2
    comm_usd = np.where(cash & ok, commission_abuse.commission_usd(cfg["momo"], t["_usd"].to_numpy()), 0.0)
    fee_usd = np.where((ty == 1) & ok, t["_usd"].to_numpy() * cfg["momo"]["cash_out_fee_rate"], 0.0)
    t["txn_id"] = make_ids("T", n)
    t["ts"] = ctx.ts(t["_ts"])
    t["txn_type"] = TYPES[ty]
    t["wallet_id"] = subs["wallet_id"].to_numpy()[o]
    t["counterparty_id"] = t["_cp"]
    t["agent_id"] = t["_agent_id"]
    t["amount"] = to_local(t["_usd"].to_numpy(), lrd, fx)
    t["currency"] = np.where(lrd, "LRD", "USD")
    t["fee"] = to_local(fee_usd, lrd, fx)
    t["agent_commission"] = to_local(comm_usd, lrd, fx)
    t["status"] = np.where(ok, "completed", "failed")
    t["_comm_usd"] = comm_usd
    t["_day"] = day
    link = dict(zip(t.loc[t["_payment_id"].notna(), "_payment_id"], t.loc[t["_payment_id"].notna(), "txn_id"]))
    payments = payments.copy()
    payments["momo_txn_id"] = payments["payment_id"].map(link)
    commission_abuse.record(ctx, t, agents)
    dup = t.iloc[np.flatnonzero(rng.random(n) < cfg["noise"]["duplicate_momo_rate"])]
    t = pd.concat([t, dup], ignore_index=True).sort_values("_ts", kind="stable").reset_index(drop=True)
    return t, payments
