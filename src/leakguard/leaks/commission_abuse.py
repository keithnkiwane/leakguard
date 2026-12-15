"""Leak 6 - agent commission abuse: (a) split transactions that farm the per-txn commission floor,
(b) circular self-dealing: puppet wallets cash in and out at the same agent."""
import numpy as np
import pandas as pd

from ..common import n_from_rate

TYPE_CASH_IN, TYPE_CASH_OUT = 0, 1


def commission_usd(cfg_momo, usd):
    return np.clip(cfg_momo["commission_rate"] * usd, cfg_momo["commission_min_usd"], cfg_momo["commission_max_usd"])


def gen_txns(ctx, subs, agents, wallet_idx) -> pd.DataFrame:
    cfg = ctx.cfg["leaks"]["commission_abuse"]
    rng = ctx.rng("leak_commission")
    na = len(agents)
    ns, nc = n_from_rate(cfg["split_agent_rate"], na), n_from_rate(cfg["circular_agent_rate"], na)
    chosen = rng.choice(na, ns + nc, replace=False)
    rows, batch_no = [], 0
    meta = []
    lo, hi = cfg["active_days"]
    wallet_ids = subs["wallet_id"].to_numpy()
    for k, a in enumerate(chosen):
        kind = "split" if k < ns else "circular"
        meta.append({"kind": kind, "agent": int(a)})
        adays = min(int(rng.integers(lo, hi + 1)), ctx.days)
        days = np.sort(rng.choice(ctx.days, adays, replace=False))
        puppets = rng.choice(wallet_idx, int(rng.integers(3, 7)), replace=False)
        for d in days:
            if kind == "split":
                for _ in range(int(rng.integers(1, 4))):
                    owner = int(rng.choice(wallet_idx))
                    total = rng.uniform(*cfg.get("split_total_usd", [120, 400]))
                    parts = int(rng.integers(*cfg.get("split_parts", [15, 40])))
                    usd = np.round(total / parts * rng.uniform(0.8, 1.2, parts), 2)
                    ts = d * 86400 + int(rng.integers(8, 18)) * 3600 + np.cumsum(rng.integers(*cfg.get("split_gap_seconds", [30, 180]), parts))
                    rows.append((np.full(parts, owner), np.full(parts, a), np.full(parts, TYPE_CASH_IN), usd, ts, k,
                                 np.full(parts, batch_no), np.full(parts, usd.sum())))
                    batch_no += 1
            else:
                for _ in range(int(rng.integers(*cfg.get("circular_rounds", [4, 13])))):
                    p = int(rng.choice(puppets))
                    usd = round(float(rng.uniform(20, 80)), 2)
                    t_in = d * 86400 + int(rng.integers(8, 18)) * 3600 + int(rng.integers(0, 3000))
                    t_out = t_in + int(rng.integers(*cfg.get("circular_delay_seconds", [300, 2400])))
                    rows.append((np.array([p, p]), np.array([a, a]), np.array([TYPE_CASH_IN, TYPE_CASH_OUT]), np.array([usd, usd]),
                                 np.array([t_in, t_out]), k, np.full(2, -1), np.zeros(2)))
    ctx.meta["commission"] = meta
    out = pd.DataFrame({
        "_owner": np.concatenate([r[0] for r in rows]), "_agent": np.concatenate([r[1] for r in rows]),
        "_type": np.concatenate([r[2] for r in rows]), "_usd": np.concatenate([r[3] for r in rows]),
        "_ts": np.concatenate([r[4] for r in rows]),
        "_leak": np.concatenate([np.full(len(r[0]), r[5]) for r in rows]).astype(np.int32),
        "_batch": np.concatenate([r[6] for r in rows]), "_batch_total": np.concatenate([r[7] for r in rows]),
    })
    out["_cp"] = agents["agent_wallet_id"].to_numpy()[out["_agent"].to_numpy()]
    out["_agent_id"] = agents["agent_id"].to_numpy()[out["_agent"].to_numpy()]
    out["_status"] = 0
    return out


def record(ctx, txns, agents):
    cm = ctx.cfg["momo"]
    leaks = txns[txns["_leak"] >= 0].drop_duplicates("txn_id")
    for k, m in enumerate(ctx.meta["commission"]):
        g = leaks[leaks["_leak"] == k]
        paid = g["_comm_usd"].sum()
        if m["kind"] == "split":
            should = commission_usd(cm, g.groupby("_batch")["_batch_total"].first().to_numpy()).sum()
            loss = paid - should
            note = (f"{g['_batch'].nunique()} large deposits split into {len(g)} small cash-ins to farm the "
                    f"{cm['commission_min_usd']} USD per-transaction commission floor; loss = paid minus commission on the unsplit amounts.")
        else:
            loss = paid
            note = (f"{len(g)} cash-in/cash-out legs between {g['_owner'].nunique()} puppet wallets and the same agent; "
                    f"net money moved is zero, loss = all commission paid.")
        ctx.add_gt("C", "commission_abuse", "txn", agents["agent_id"].iloc[m["agent"]], g["txn_id"], loss,
                   int(g["_ts"].min() // 86400), int(g["_ts"].max() // 86400), f"{m['kind']}: " + note)
