"""CDR (mediation) generation and assembly, including the noise: duplicates, late arrivals, nulls."""
import numpy as np
import pandas as pd

from ..common import make_ids
from .reference import EVENTS

HOUR_W = np.array([1, 1, 1, 1, 1, 2, 4, 6, 8, 9, 9, 9, 9, 9, 9, 9, 9, 10, 10, 9, 7, 5, 3, 2], dtype=float)
HOUR_W /= HOUR_W.sum()
CONTACT_BASE = 23177 * 10 ** 7


def contact_number(sub_idx, k):
    """Deterministic 'address book' entry k of a subscriber, as a 12-digit MSISDN."""
    return CONTACT_BASE + (sub_idx * 7919 + k * 104729) % 10 ** 7


def gen_cdrs(ctx, subs) -> dict:
    """Normal usage. Returns raw arrays (assemble() turns them into the CDR table)."""
    rng = ctx.rng("cdrs")
    u = ctx.cfg["usage"]
    n = len(subs)
    mult, act = subs["_mult"].to_numpy(), subs["_act_off"].to_numpy()
    ncont = subs["_ncont"].to_numpy()
    cols = {k: [] for k in ("sub_idx", "ts", "ev", "dur", "mb", "b")}
    for d in range(ctx.days):
        wk = 0.85 if d % 7 in (5, 6) else 1.0
        counts = rng.poisson(u["cdrs_per_sub_day"] * mult * wk * (act <= d))
        tot = int(counts.sum())
        si = np.repeat(np.arange(n), counts)
        ev = rng.choice(3, size=tot, p=u["event_mix"])
        ts = d * 86400 + rng.choice(24, size=tot, p=HOUR_W) * 3600 + rng.integers(0, 3600, tot)
        dur = np.zeros(tot, dtype=np.int64)
        v, dt = ev == 0, ev == 2
        dur[v] = np.clip(rng.lognormal(np.log(70), 0.9, v.sum()), 1, 3600).astype(np.int64)
        dur[dt] = np.clip(rng.lognormal(np.log(300), 1.0, dt.sum()), 10, 7200).astype(np.int64)
        mb = np.full(tot, np.nan)
        mb[dt] = np.round(np.clip(rng.lognormal(np.log(18), 1.0, dt.sum()), 0.05, 1500), 3)
        k = (rng.random(tot) * ncont[si]).astype(np.int64)
        b = contact_number(si.astype(np.int64), k)
        b[dt] = -1                                   # data sessions have no called number
        for key, arr in zip(cols, (si, ts, ev, dur, mb, b)):
            cols[key].append(arr)
    out = {k: np.concatenate(v) for k, v in cols.items()}
    out["leak"] = np.full(len(out["ts"]), -1, dtype=np.int32)
    return out


def assemble(ctx, subs, raws: list):
    """Merge raw usage, add noise, assign ids. Returns (unique_cdrs, all_cdrs_incl_duplicates)."""
    rng = ctx.rng("assemble")
    nz = ctx.cfg["noise"]
    r = {k: np.concatenate([x[k] for x in raws]) for k in raws[0]}
    order = np.argsort(r["ts"], kind="stable")
    r = {k: v[order] for k, v in r.items()}
    n = len(r["ts"])
    # noise: missing called number on a few non-data, non-leak CDRs
    null_b = (r["ev"] != 2) & (r["leak"] < 0) & (rng.random(n) < nz["null_b_number_rate"])
    r["b"] = np.where(null_b, -1, r["b"])
    # noise: normal delay to mediation, plus a few CDRs arriving 1-3 days late
    ingest = r["ts"] + r["dur"] + rng.integers(300, 5400, n)
    late = rng.random(n) < nz["late_cdr_rate"]
    ingest = ingest + np.where(late, rng.integers(1, 4, n) * 86400 + rng.integers(0, 43200, n), 0)
    keep = ingest < ctx.end_s                         # not yet received at the end of the window
    r = {k: v[keep] for k, v in r.items()}
    ingest = ingest[keep]
    n = len(ingest)
    si, ts, ev = r["sub_idx"], r["ts"], r["ev"]
    day = ts // 86400
    sw = subs["_switch"].to_numpy()[si]
    codes = sw * 100000 + day * 10 + (ts % 86400) // 21600
    uc, inv = np.unique(codes, return_inverse=True)
    names = np.array([f"MF-SW{c // 100000 + 1}-{ctx.date_of((c % 100000) // 10)}-B{c % 10}" for c in uc], dtype=object)
    bmask = r["b"] < 0
    df = pd.DataFrame({
        "cdr_id": make_ids("C", n),
        "sub_id": subs["sub_id"].to_numpy()[si],
        "msisdn": subs["msisdn"].to_numpy()[si],
        "event_type": np.array(EVENTS, dtype=object)[ev],
        "start_ts": ctx.ts(ts),
        "duration_sec": r["dur"],
        "data_mb": r["mb"],
        "b_number": pd.arrays.IntegerArray(np.where(bmask, 0, r["b"]), bmask),
        "switch_id": np.array([f"SW{s + 1}" for s in range(ctx.cfg["general"]["switches"])], dtype=object)[sw],
        "mediation_file": names[inv],
        "ingested_ts": ctx.ts(ingest),
        "_sub_idx": si, "_day": day, "_ev": ev, "_leak": r["leak"],
    })
    dup = np.flatnonzero(rng.random(n) < nz["cdr_duplicate_rate"])
    dups = df.iloc[dup].copy()
    dd = rng.integers(600, 21600, len(dups))
    dups["ingested_ts"] = dups["ingested_ts"].to_numpy() + dd.astype("timedelta64[s]")
    dups = dups[dups["ingested_ts"].to_numpy() < ctx.ts(ctx.end_s)]
    allc = pd.concat([df, dups], ignore_index=True).sort_values("ingested_ts", kind="stable").reset_index(drop=True)
    return df, allc
