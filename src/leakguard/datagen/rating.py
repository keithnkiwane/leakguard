"""Rating: turns each unique CDR into a billing record and (prepaid only) a balance deduction."""
import numpy as np
import pandas as pd

from ..common import from_local, make_ids, to_local
from .reference import PLAN_IDS, RATE, promos


def rate_usage(ctx, subs, cdrs):
    rng = ctx.rng("rating")
    nz = ctx.cfg["noise"]
    n = len(cdrs)
    si, ev, day = cdrs["_sub_idx"].to_numpy(), cdrs["_ev"].to_numpy(), cdrs["_day"].to_numpy()
    plan = subs["_plan_idx"].to_numpy()[si]
    lrd = subs["_lrd"].to_numpy()[si]
    dur = cdrs["duration_sec"].to_numpy()
    mb = np.nan_to_num(cdrs["data_mb"].to_numpy())
    qty = np.where(ev == 0, np.ceil(dur / 60), np.where(ev == 1, 1.0, mb))
    promo = np.ones(n)
    for _, p, e, d0, d1, disc in promos(ctx.days):
        promo[(plan == p) & (ev == e) & (day >= d0) & (day <= d1)] *= 1 - disc
    rate = RATE[plan, ev] * promo
    fx = ctx.fx[day]
    usd = qty * rate
    amount = to_local(usd, lrd, fx)

    # when rating ran: normally within a day of arrival, sometimes 1-3 days late (noise)
    delay = rng.integers(3600, 72000, n) + np.where(rng.random(n) < nz["late_billing_rate"], rng.integers(1, 4, n) * 86400, 0)
    rated = cdrs["ingested_ts"].to_numpy() + delay.astype("timedelta64[s]")
    ok = rated < ctx.ts(ctx.end_s)                    # rating not yet run at the end of the window = pending
    fx_null = lrd & (rng.random(n) < nz["null_fx_rate"])
    bills = pd.DataFrame({
        "cdr_id": cdrs["cdr_id"].to_numpy(), "sub_id": cdrs["sub_id"].to_numpy(),
        "plan_id_applied": PLAN_IDS[plan], "billed_qty": np.round(qty, 3),
        "rate_applied_usd": np.round(rate, 6), "amount": amount,
        "currency": np.where(lrd, "LRD", "USD"), "fx_rate": np.where(fx_null, np.nan, np.where(lrd, fx, 1.0)),
        "rated_ts": rated, "billing_date": rated.astype("datetime64[D]").astype("datetime64[s]"),
        "_sub_idx": si, "_day": day, "_ev": ev, "_promo": promo, "_fx": fx, "_lrd": lrd,
        "_plan_applied": plan, "_usd_correct": usd, "_usd_applied": usd,
    })[ok].sort_values("rated_ts", kind="stable").reset_index(drop=True)
    bills.insert(0, "bill_id", make_ids("B", len(bills)))

    pre = subs["_prepaid"].to_numpy()[si]
    bucket = np.where(rng.random(n) < 0.85, "main", "bundle").astype(object)
    bucket[rng.random(n) < nz["null_bucket_rate"]] = None
    deds = pd.DataFrame({
        "sub_id": cdrs["sub_id"].to_numpy(), "cdr_id": cdrs["cdr_id"].to_numpy(), "ts": cdrs["start_ts"].to_numpy(),
        "amount": amount, "currency": np.where(lrd, "LRD", "USD"), "balance_bucket": bucket,
        "_sub_idx": si, "_day": day, "_lrd": lrd, "_fx": fx, "_usd_rated": usd, "_usd_deducted": from_local(amount, lrd, fx),
    })[pre].sort_values("ts", kind="stable").reset_index(drop=True)
    deds.insert(0, "deduction_id", make_ids("D", len(deds)))
    return bills, deds
