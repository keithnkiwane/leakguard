"""Leak 5 - mobile money float mismatch: the e-money ledger credits an agent's float top-up but the bank
received less (or nothing)."""
import numpy as np

from ..common import n_from_rate


def inject(ctx, topups, bank):
    """topups: ledger top-ups (ref_id, agent_id, usd, day). bank: bank rows aligned to topups (amount, drop flag)."""
    cfg = ctx.cfg["leaks"]["float_mismatch"]
    rng = ctx.rng("leak_float")
    chosen = rng.choice(len(topups), min(n_from_rate(cfg["topup_rate"], len(topups)), len(topups)), replace=False)
    chosen = np.sort(chosen)
    short = rng.random(len(chosen)) < cfg["short_share"]
    gap = rng.uniform(*cfg["gap_fraction"], len(chosen))
    drop = np.zeros(len(topups), dtype=bool)
    factor = np.ones(len(topups))
    for i, s, g in zip(chosen, short, gap):
        row = topups.iloc[i]
        if s:
            factor[i] = 1 - g
            loss, note = row["usd"] * g, f"Bank received {100 * (1 - g):.0f}% of the {row['usd']:.2f} USD float top-up credited in the e-money ledger."
        else:
            drop[i] = True
            loss, note = row["usd"], f"Float top-up of {row['usd']:.2f} USD credited in the e-money ledger; no matching bank deposit."
        ctx.add_gt("F", "float_mismatch", "topup", row["agent_id"], [row["ref_id"]], loss, row["day"], row["day"], note)
    return drop, factor
