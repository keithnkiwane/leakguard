"""Agent float ledger (e-money side) and bank ledger (trust account side)."""
import numpy as np
import pandas as pd

from ..common import make_ids
from ..leaks import float_mismatch

OPENING_FLOAT_USD = 5000.0


def build_ledgers(ctx, txns, agents):
    rng = ctx.rng("ledgers")
    nz = ctx.cfg["noise"]
    na = len(agents)
    t = txns.drop_duplicates("txn_id")
    t = t[(t["status"] == "completed") & (t["_type"] < 2)]
    delta = np.where(t["_type"].to_numpy() == 0, -1.0, 1.0) * t["_usd"].to_numpy()   # cash-in drains agent float
    mv = pd.DataFrame({"agent": t["_agent"].to_numpy(), "ts": t["_ts"].to_numpy(), "type": np.where(t["_type"].to_numpy() == 0, "cash_in", "cash_out"),
                       "ref": t["txn_id"].to_numpy(), "delta": np.round(delta, 2)})

    # weekly top-up = last week's net outflow + 10% buffer
    wk = t["_day"].to_numpy() // 7
    net = pd.DataFrame({"agent": t["_agent"].to_numpy(), "wk": wk, "out": -delta}).groupby(["agent", "wk"])["out"].sum().reset_index()
    net = net[(net["out"] > 5) & ((net["wk"] + 1) * 7 < ctx.days)]
    tday = (net["wk"].to_numpy() + 1) * 7
    tup = pd.DataFrame({"agent": net["agent"].to_numpy(), "day": tday, "usd": np.round(net["out"].to_numpy() * 1.1, 2),
                        "ts": tday * 86400 + 6 * 3600 + rng.integers(0, 3600, len(net))})
    tup = tup.sort_values(["ts", "agent"], kind="stable").reset_index(drop=True)
    tup["ref_id"] = make_ids("FT", len(tup))
    tup["agent_id"] = agents["agent_id"].to_numpy()[tup["agent"].to_numpy()]

    # --- bank side (one deposit per top-up) with normal timing / fx noise
    lrd = (agents["settlement_currency"].to_numpy() == "LRD")[tup["agent"].to_numpy()]
    vday = tup["day"].to_numpy() + (rng.random(len(tup)) < nz["bank_t_plus_1_rate"]).astype(int)
    if nz.get("bank_t_plus_2_rate", 0) > 0:                     # hard mode: some deposits land two days late
        vday = vday + (rng.random(len(tup)) < nz["bank_t_plus_2_rate"]).astype(int)
    jitter = 1 + rng.uniform(-nz["bank_fx_jitter"], nz["bank_fx_jitter"], len(tup))
    amount = np.where(lrd, np.round(tup["usd"].to_numpy() * ctx.fx[vday] * jitter, 2), tup["usd"].to_numpy())
    drop, factor = float_mismatch.inject(ctx, tup, None)
    amount = np.round(amount * factor, 2)
    ref = tup["ref_id"].to_numpy().astype(object)
    ref[(rng.random(len(tup)) < nz["bank_null_ref_rate"]) & (factor == 1) & ~drop] = None   # noise: narrative lost
    bank = pd.DataFrame({
        "value_date": ctx.ts(vday * 86400), "ref_id": ref, "agent_id": tup["agent_id"].to_numpy(),
        "amount": amount, "currency": np.where(lrd, "LRD", "USD"),
        "bank_account": np.where(lrd, "TRUST-LRD-01", "TRUST-USD-01"),
    })[~drop]
    if nz.get("bank_split_rate", 0) > 0:                         # hard mode: a deposit arrives in two parts, the 2nd 2-4 days later
        pick = rng.random(len(bank)) < nz["bank_split_rate"]
        first = np.round(bank["amount"].to_numpy() * rng.uniform(0.3, 0.8, len(bank)), 2)
        second = bank[pick].copy()
        second["amount"] = np.round(bank["amount"].to_numpy()[pick] - first[pick], 2)
        second["value_date"] = second["value_date"].to_numpy() + (rng.integers(2, 5, pick.sum()) * 86400).astype("timedelta64[s]")
        bank.loc[pick, "amount"] = first[pick]
        bank = pd.concat([bank, second], ignore_index=True)
    bank = bank.sort_values("value_date", kind="stable").reset_index(drop=True)
    bank.insert(0, "bank_txn_id", make_ids("BK", len(bank)))

    # --- e-money float ledger
    top = pd.DataFrame({"agent": tup["agent"].to_numpy(), "ts": tup["ts"].to_numpy(), "type": "float_topup",
                        "ref": tup["ref_id"].to_numpy(), "delta": tup["usd"].to_numpy()})
    fl = pd.concat([mv, top], ignore_index=True).sort_values(["ts", "agent"], kind="stable").reset_index(drop=True)
    fl["bal"] = np.round(OPENING_FLOAT_USD + fl.groupby("agent")["delta"].cumsum(), 2)
    ledger = pd.DataFrame({
        "entry_id": make_ids("FL", len(fl)), "agent_id": agents["agent_id"].to_numpy()[fl["agent"].to_numpy()],
        "ts": ctx.ts(fl["ts"]), "entry_type": fl["type"].to_numpy(), "ref_id": fl["ref"].to_numpy(),
        "float_delta_usd": fl["delta"].to_numpy(), "balance_after_usd": fl["bal"].to_numpy(),
    })
    return ledger, bank
