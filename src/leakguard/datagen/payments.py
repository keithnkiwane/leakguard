"""Payments: prepaid top-ups and postpaid bill payments (with retry duplicates)."""
import numpy as np
import pandas as pd

from ..common import make_ids, to_local

TOPUP_USD = np.array([0.5, 1, 2, 3, 5, 10])
TOPUP_P = np.array([0.20, 0.25, 0.20, 0.15, 0.12, 0.08])
HOURS = np.arange(6, 23)


def build_payments(ctx, subs, bills):
    rng = ctx.rng("payments")
    nz = ctx.cfg["noise"]
    days, n = ctx.days, len(subs)
    prepaid, wallet = subs["_prepaid"].to_numpy(), subs["_wallet"].to_numpy()
    lrd, act = subs["_lrd"].to_numpy(), subs["_act_off"].to_numpy()
    cons = np.zeros(n)
    np.add.at(cons, bills["_sub_idx"].to_numpy(), bills["_usd_applied"].to_numpy())

    # prepaid top-ups: enough of them to cover consumption
    active = prepaid & (act < days)
    cnt = np.where(active, np.maximum(1, np.rint(cons / 2.4)), 0).astype(int)
    si = np.repeat(np.arange(n), cnt)
    lo = np.maximum(act[si], 0)
    day = lo + (rng.random(len(si)) * (days - lo)).astype(int)
    usd = rng.choice(TOPUP_USD, size=len(si), p=TOPUP_P)
    u = rng.random(len(si))
    w = wallet[si]
    chan = np.where(w, np.select([u < 0.4, u < 0.7, u < 0.9], ["momo", "agent_voucher", "scratch_card"], "bank"),
                    np.select([u < 0.5, u < 0.9], ["agent_voucher", "scratch_card"], "bank"))
    pre = pd.DataFrame({"_sub_idx": si, "_day": day, "_usd": usd, "channel": chan,
                        "_ts": day * 86400 + rng.choice(HOURS, len(si)) * 3600 + rng.integers(0, 3600, len(si))})

    # postpaid: one payment per 30-day cycle, a few late / partial / missing
    pb = bills[~subs["_prepaid"].to_numpy()[bills["_sub_idx"].to_numpy()]]
    cyc = (pb["_day"] // 30).to_numpy()
    g = pd.DataFrame({"s": pb["_sub_idx"].to_numpy(), "c": cyc, "usd": pb["_usd_applied"].to_numpy()}).groupby(["s", "c"], sort=True)["usd"].sum().reset_index()
    pay_day = (g["c"].to_numpy() + 1) * 30 + rng.integers(1, 6, len(g)) + np.where(rng.random(len(g)) < 0.08, rng.integers(5, 16, len(g)), 0)
    ratio = np.select([rng.random(len(g)) < 0.05, rng.random(len(g)) < 0.10], [0.0, 0.5], 1.0)
    keep = (pay_day < days) & (ratio > 0)
    g, pay_day, ratio = g[keep], pay_day[keep], ratio[keep]
    gs = g["s"].to_numpy()
    uu = rng.random(len(g))
    post = pd.DataFrame({"_sub_idx": gs, "_day": pay_day, "_usd": g["usd"].to_numpy() * ratio,
                         "channel": np.where(wallet[gs], np.select([uu < 0.35, uu < 0.75], ["momo", "bank"], "agent_cash"),
                                              np.select([uu < 0.6], ["bank"], "agent_cash")),
                         "_ts": pay_day * 86400 + rng.choice(HOURS, len(g)) * 3600 + rng.integers(0, 3600, len(g))})
    p = pd.concat([pre, post], ignore_index=True).sort_values("_ts", kind="stable").reset_index(drop=True)
    s = p["_sub_idx"].to_numpy()
    d = p["_day"].to_numpy()
    p["payment_id"] = make_ids("PAY", len(p))
    p["sub_id"] = subs["sub_id"].to_numpy()[s]
    p["ts"] = ctx.ts(p["_ts"])
    p["amount"] = to_local(p["_usd"].to_numpy(), lrd[s], ctx.fx[d])
    p["currency"] = np.where(lrd[s], "LRD", "USD")
    p["_lrd"] = lrd[s]
    p["_prepaid"] = prepaid[s]
    p["momo_txn_id"] = None                           # filled in once mobile money ids exist
    null_ch = rng.random(len(p)) < 0.01               # noise: channel missing
    p.loc[null_ch & (p["channel"] != "momo"), "channel"] = None
    return p


def add_duplicates(ctx, payments):
    rng = ctx.rng("payment_dups")
    dup = payments.iloc[np.flatnonzero(rng.random(len(payments)) < ctx.cfg["noise"]["duplicate_payment_rate"])]
    return pd.concat([payments, dup], ignore_index=True).sort_values("ts", kind="stable").reset_index(drop=True)
