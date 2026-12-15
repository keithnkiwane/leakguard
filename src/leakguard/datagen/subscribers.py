"""Subscriber base. Columns starting with _ are generator-internal and never exported."""
import numpy as np
import pandas as pd

from .reference import PLAN_IDS, REGIONS


def build_subscribers(ctx) -> pd.DataFrame:
    cfg = ctx.cfg
    rng = ctx.rng("subscribers")
    n, days = cfg["general"]["subscribers"], ctx.days
    u, nz = cfg["usage"], cfg["noise"]
    idx = np.arange(n)
    prepaid = rng.random(n) < u["prepaid_share"]
    plan = np.where(prepaid, rng.choice([0, 1, 2], size=n, p=[0.5, 0.3, 0.2]), rng.choice([3, 4], size=n, p=[0.8, 0.2]))
    lrd = prepaid & (rng.random(n) < u["lrd_share_prepaid"])
    wallet = rng.random(n) < u["wallet_share"]
    act_off = np.where(rng.random(n) < 0.9, -rng.integers(1, 1500, n), rng.integers(0, days, n))
    mult = rng.lognormal(-0.5 * 0.81, 0.9, n)
    heavy = rng.random(n) < nz["heavy_user_rate"]          # legit call-centre style lines
    mult = np.where(heavy, rng.uniform(20, 60, n), mult)
    ncont = np.clip(np.round(rng.lognormal(np.log(7), 0.5, n)), 2, 40).astype(int)
    ncont[heavy] = 3
    region = REGIONS[rng.integers(0, len(REGIONS), n)]
    sub_ids = np.array([f"S{i + 1:06d}" for i in idx], dtype=object)
    wallet_ids = np.array([f"W{i + 1:06d}" if w else None for i, w in zip(idx, wallet)], dtype=object)
    activation = ctx.ts((act_off.astype("int64")) * 86400)
    return pd.DataFrame({
        "sub_id": sub_ids,
        "msisdn": np.array([f"23177{i + 1:07d}" for i in idx], dtype=object),
        "plan_id": PLAN_IDS[plan],
        "sub_type": np.where(prepaid, "prepaid", "postpaid"),
        "currency": np.where(lrd, "LRD", "USD"),
        "wallet_id": wallet_ids,
        "region": region,
        "activation_date": activation,
        "_plan_idx": plan, "_prepaid": prepaid, "_lrd": lrd, "_wallet": wallet, "_act_off": act_off,
        "_mult": mult, "_heavy": heavy, "_ncont": ncont, "_switch": idx % cfg["general"]["switches"],
    })
