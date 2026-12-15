"""Orchestrates Phase 1: builds every table and the ground truth. Pure function of the config (incl. seed)."""
import pandas as pd

from ..leaks import interconnect_bypass, misrating, prepaid_mismatch, unbilled
from . import ledgers, momo, payments, rating, usage
from .context import Ctx
from .reference import exchange_rates_table, promotions_table, rate_plans_table
from .subscribers import build_subscribers

GT_COLUMNS = ["leak_id", "leak_type", "entity_type", "primary_entity", "n_affected", "affected_ids",
              "true_loss_usd", "injected_on", "last_seen_on", "notes"]


def _public(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]].reset_index(drop=True)


def generate(cfg: dict) -> dict:
    """Returns {table_name: DataFrame, ..., 'ground_truth': DataFrame}."""
    ctx = Ctx(cfg)
    subs = build_subscribers(ctx)
    agents = momo.build_agents(ctx)

    # usage -> mediation (CDRs): normal traffic + SIM-box traffic, then noise
    raws = [usage.gen_cdrs(ctx, subs), interconnect_bypass.gen_cdrs(ctx, subs)]
    cdr_unique, cdr_all = usage.assemble(ctx, subs, raws)
    interconnect_bypass.record(ctx, subs, cdr_unique)

    # rating -> billing / prepaid balance, then leaks 1-3 on top of the clean records
    bills, deds = rating.rate_usage(ctx, subs, cdr_unique)
    bills, deds = unbilled.inject(ctx, cdr_unique, bills, deds)
    misrated = misrating.inject(ctx, subs, bills, deds)
    prepaid_mismatch.inject(ctx, subs, deds, misrated)

    # payments, mobile money (leak 6), float + bank ledgers (leak 5)
    pays = payments.build_payments(ctx, subs, bills)
    txns, pays = momo.build_txns(ctx, subs, agents, pays)
    pays = payments.add_duplicates(ctx, pays)
    float_ledger, bank = ledgers.build_ledgers(ctx, txns, agents)

    pays_out = _public(pays.assign(sub_id=pays["sub_id"]))
    pays_out = pays_out[["payment_id", "sub_id", "ts", "amount", "currency", "channel", "momo_txn_id"]]
    gt = pd.DataFrame(ctx.gt, columns=GT_COLUMNS).sort_values("leak_id").reset_index(drop=True)
    return {
        "subscribers": _public(subs),
        "agents": _public(agents),
        "rate_plans": rate_plans_table(cfg["general"]["start_date"]),
        "promotions": promotions_table(ctx),
        "exchange_rates": exchange_rates_table(ctx),
        "cdrs": _public(cdr_all),
        "billing_records": _public(bills),
        "prepaid_deductions": _public(deds),
        "payments": pays_out,
        "momo_transactions": _public(txns)[["txn_id", "ts", "txn_type", "wallet_id", "counterparty_id", "agent_id", "amount",
                                            "currency", "fee", "agent_commission", "status"]],
        "agent_float_ledger": float_ledger,
        "bank_ledger": bank,
        "ground_truth": gt,
    }
