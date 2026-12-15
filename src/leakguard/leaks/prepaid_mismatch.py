"""Leak 3 - prepaid deduction mismatch: balance reduced by a different amount than the rated usage."""
import numpy as np

from ..common import from_local, n_from_rate, round_money


def inject(ctx, subs, deds, skip: set):
    cfg = ctx.cfg["leaks"]["prepaid_mismatch"]
    rng = ctx.rng("leak_prepaid")
    counts = deds["_sub_idx"].value_counts()
    pool = np.sort(np.array([s for s in counts.index[counts >= 8] if cfg.get("allow_same_subscriber") or int(s) not in skip]))
    n = n_from_rate(cfg["sub_rate"], int(subs["_prepaid"].sum()))
    chosen = rng.choice(pool, min(n, len(pool)), replace=False)
    by_sub = deds.groupby("_sub_idx").indices
    day = deds["_day"].to_numpy()
    amt = deds["amount"].to_numpy().copy()
    lrd, fx, rated = deds["_lrd"].to_numpy(), deds["_fx"].to_numpy(), deds["_usd_rated"].to_numpy()
    w0, w1 = cfg["window_days"]
    for s in chosen:
        rows = by_sub[s]
        t0 = day[rows][rng.integers(len(rows))]
        lo = max(0, t0 - rng.integers(0, 3))
        hi = min(ctx.days - 1, lo + rng.integers(w0, w1 + 1) - 1)
        sel = rows[(day[rows] >= lo) & (day[rows] <= hi)]
        under = rng.random() < cfg["under_deduction_share"]
        factor = rng.uniform(*cfg.get("under_factor", [0.5, 0.9])) if under else rng.uniform(*cfg.get("over_factor", [1.1, 1.4]))
        amt[sel] = round_money(amt[sel] * factor, lrd[sel])
        got = from_local(amt[sel], lrd[sel], fx[sel])
        loss = np.abs(rated[sel] - got).sum()
        ctx.add_gt("P", "prepaid_mismatch", "deduction", subs["sub_id"].iloc[s], deds["deduction_id"].to_numpy()[sel], loss, day[sel].min(), day[sel].max(),
                   f"Balance reduced at {factor:.2f}x the rated usage ({'under-deduction: revenue lost' if under else 'over-deduction: customer overcharged'}).")
    deds["amount"] = amt
    deds["_usd_deducted"] = from_local(amt, lrd, fx)
