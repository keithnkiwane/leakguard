"""Leak 4 - interconnect bypass / SIM-box: SIMs that make huge numbers of short calls to many unique numbers."""
import numpy as np

from ..common import n_from_rate
from ..datagen.usage import CONTACT_BASE


def gen_cdrs(ctx, subs) -> dict:
    cfg = ctx.cfg["leaks"]["interconnect_bypass"]
    rng = ctx.rng("leak_simbox")
    ok = np.flatnonzero(subs["_prepaid"].to_numpy() & ~subs["_heavy"].to_numpy() & (subs["_act_off"].to_numpy() <= 0))
    sims = rng.choice(ok, n_from_rate(cfg["sim_rate"], len(subs)), replace=False)
    out = {k: [] for k in ("sub_idx", "ts", "ev", "dur", "mb", "b", "leak")}
    for k, s in enumerate(sims):
        ad = min(ctx.days, int(rng.integers(cfg["active_days"][0], cfg["active_days"][1] + 1)))
        d0 = int(rng.integers(0, ctx.days - ad + 1))
        for d in range(d0, d0 + ad):
            c = int(rng.integers(cfg["calls_per_day"][0], cfg["calls_per_day"][1] + 1))
            out["sub_idx"].append(np.full(c, s))
            out["ts"].append(d * 86400 + rng.integers(0, 86400, c))        # SIM boxes run around the clock
            out["ev"].append(np.zeros(c, dtype=int))
            out["dur"].append(rng.integers(cfg["call_seconds"][0], cfg["call_seconds"][1] + 1, c))
            out["mb"].append(np.full(c, np.nan))
            b = CONTACT_BASE + rng.integers(0, 10 ** 7, c)                  # almost every call goes to a new number
            if cfg.get("unique_share", 1.0) < 1.0:                          # hard mode: part of the traffic repeats a few numbers
                rep = rng.random(c) >= cfg["unique_share"]
                b[rep] = CONTACT_BASE + (s * 7919 + rng.integers(0, 5, rep.sum()) * 104729) % 10 ** 7
            out["b"].append(b)
            out["leak"].append(np.full(c, k, dtype=np.int32))
    return {k: np.concatenate(v) for k, v in out.items()}


def record(ctx, subs, cdrs):
    cfg = ctx.cfg["leaks"]["interconnect_bypass"]
    sb = cdrs[cdrs["_leak"] >= 0]
    for _, g in sb.groupby("_leak", sort=True):
        minutes = g["duration_sec"].sum() / 60
        ctx.add_gt("B", "interconnect_bypass", "cdr", g["sub_id"].iloc[0], g["cdr_id"], minutes * cfg["lost_usd_per_min"],
                   g["_day"].min(), g["_day"].max(),
                   f"{len(g)} short calls ({minutes:.0f} min) to {g['b_number'].nunique()} unique numbers; "
                   f"loss = minutes x {cfg['lost_usd_per_min']} USD/min unpaid termination fee.")
