"""Leak 1 - unbilled usage: whole mediation files whose CDRs never reach billing."""
import numpy as np

from ..common import n_from_rate


def inject(ctx, cdrs, bills, deds):
    cfg = ctx.cfg["leaks"]["unbilled"]
    rng = ctx.rng("leak_unbilled")
    fday = cdrs.groupby("mediation_file")["_day"].max()
    files = np.sort(fday.index[fday.to_numpy() <= ctx.days - 4].to_numpy())   # leave the pending tail alone
    chosen = rng.choice(files, min(n_from_rate(cfg["file_drop_rate"], len(fday)), len(files)), replace=False)
    frac = dict(zip(chosen, rng.uniform(cfg["min_drop_fraction"], 1.0, len(chosen))))
    cdr_file = cdrs.set_index("cdr_id")["mediation_file"]
    bfile = bills["cdr_id"].map(cdr_file)
    pf = bfile.map(frac).fillna(0.0).to_numpy()
    simbox = bills["cdr_id"].map(cdrs.set_index("cdr_id")["_leak"]).to_numpy() >= 0   # keep leak types disjoint
    drop = (rng.random(len(bills)) < pf) & ~simbox
    dropped = bills[drop]
    for f in sorted(chosen):
        g = dropped[bfile[drop].to_numpy() == f]
        if g.empty:
            continue
        ctx.add_gt("U", "unbilled_usage", "cdr", f, g["cdr_id"], g["_usd_correct"].sum(), g["_day"].min(), g["_day"].max(),
                   f"Mediation file {f}: {len(g)} CDRs never loaded into billing (and never charged to the balance). "
                   f"Offline-charging file rejected; usage was free.")
    gone = set(dropped["cdr_id"])
    return bills[~drop].reset_index(drop=True), deds[~deds["cdr_id"].isin(gone)].reset_index(drop=True)
