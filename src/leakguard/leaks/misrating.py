"""Leak 2 - misrating: a subscriber is rated on the wrong plan (e.g. plan migration not applied) for a window."""
import numpy as np
import pandas as pd

from ..common import from_local, n_from_rate, to_local
from ..datagen.reference import PLAN_GROUPS, PLAN_IDS, RATE


def inject(ctx, subs, bills, deds):
    cfg = ctx.cfg["leaks"]["misrating"]
    rng = ctx.rng("leak_misrating")
    counts = bills["_sub_idx"].value_counts()
    pool = np.sort(counts.index[counts >= 8].to_numpy())
    chosen = rng.choice(pool, min(n_from_rate(cfg["sub_rate"], len(subs)), len(pool)), replace=False)
    by_sub = bills.groupby("_sub_idx").indices
    day, ev, qty = bills["_day"].to_numpy(), bills["_ev"].to_numpy(), bills["billed_qty"].to_numpy()
    promo, fx, lrd = bills["_promo"].to_numpy(), bills["_fx"].to_numpy(), bills["_lrd"].to_numpy()
    usd_ok = bills["_usd_correct"].to_numpy()
    plan_applied = bills["_plan_applied"].to_numpy().copy()
    rate = bills["rate_applied_usd"].to_numpy().copy()
    usd_app = bills["_usd_applied"].to_numpy().copy()
    changed = np.zeros(len(bills), dtype=bool)
    sub_plan = subs["_plan_idx"].to_numpy()
    w0, w1 = cfg["window_days"]
    hit = set()
    for s in chosen:
        rows = by_sub[s]
        t0 = day[rows][rng.integers(len(rows))]
        lo = max(0, t0 - rng.integers(0, 6))
        hi = min(ctx.days - 1, lo + rng.integers(w0, w1 + 1) - 1)
        sel = rows[(day[rows] >= lo) & (day[rows] <= hi)]
        if cfg.get("record_share", 1.0) < 1.0:                   # hard mode: only some records in the window are hit
            keep = rng.random(len(sel)) < cfg["record_share"]
            sel = sel[keep] if keep.any() else sel[:1]
        if cfg.get("rate_factor"):                                # hard mode: small rate-table error on the right plan
            factor = rng.uniform(*cfg["rate_factor"])
            wrong = sub_plan[s]
            new_rate = RATE[wrong, ev[sel]] * promo[sel] * factor
        else:                                                     # default: rated on another plan
            factor = None
            group = [p for p in PLAN_GROUPS["prepaid" if sub_plan[s] < 3 else "postpaid"] if p != sub_plan[s]]
            wrong = group[rng.integers(len(group))]
            new_rate = RATE[wrong, ev[sel]] * promo[sel]
        rate[sel], plan_applied[sel], usd_app[sel], changed[sel] = new_rate, wrong, qty[sel] * new_rate, True
        loss = np.abs(usd_app[sel] - usd_ok[sel]).sum()
        direction = "under-rated (revenue lost)" if (usd_app[sel] - usd_ok[sel]).sum() < 0 else "over-rated (customer overcharged)"
        ctx.add_gt("M", "misrating", "bill", subs["sub_id"].iloc[s], bills["bill_id"].to_numpy()[sel], loss, day[sel].min(), day[sel].max(),
                   (f"Rated at {factor:.3f}x the {PLAN_IDS[wrong]} plan rate (rate-table error); {direction}." if factor else
                    f"Billed on {PLAN_IDS[wrong]} instead of {PLAN_IDS[sub_plan[s]]}; {direction}."))
        hit.add(int(s))
    bills["rate_applied_usd"] = np.round(rate, 6)
    bills["plan_id_applied"] = PLAN_IDS[plan_applied]
    bills["_plan_applied"] = plan_applied
    bills["_usd_applied"] = usd_app
    new_amt = to_local(qty * rate, lrd, fx)
    bills["amount"] = np.where(changed, new_amt, bills["amount"].to_numpy())
    # prepaid balance follows the (wrong) rate, so this is NOT also a deduction mismatch
    m = pd.Series(new_amt[changed], index=bills["cdr_id"].to_numpy()[changed])
    dm = deds["cdr_id"].isin(m.index).to_numpy()
    deds.loc[dm, "amount"] = deds.loc[dm, "cdr_id"].map(m).to_numpy()
    rated = pd.Series((qty * rate)[changed], index=bills["cdr_id"].to_numpy()[changed])
    deds.loc[dm, "_usd_rated"] = deds.loc[dm, "cdr_id"].map(rated).to_numpy()      # the balance follows what was billed
    deds["_usd_deducted"] = from_local(deds["amount"].to_numpy(), deds["_lrd"].to_numpy(), deds["_fx"].to_numpy())
    return hit
