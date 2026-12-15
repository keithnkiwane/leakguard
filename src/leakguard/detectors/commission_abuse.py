"""Detector 6 - agent commission abuse.
(a) Split transactions (structuring): one wallet makes >= N completed cash-ins at one agent within one day that earn
    clearly more commission than one cash-in of the total would (the per-transaction floor is farmed), and the agent
    does it repeatedly (>= split_min_batches batches). Spreading the parts over hours does not hide it. Loss = commission
    paid minus the commission one unsplit cash-in of the total would have earned (per-transaction floor is what is farmed).
(b) Circular self-dealing: the same wallet cashes in and then out the same amount at the same agent within 12 hours, repeatedly,
    across several wallets. Loss = all commission paid on those legs.
Busy agents with many different customers are not flagged because both rules look at one wallet at one agent."""
import numpy as np

from .base import Finding, Params, number, query, sample_rows

LEAK = "commission_abuse"


def _split(con, p: Params):
    batches_sql = f"""SELECT agent_id, wallet_id, d, count(*) AS n_txns, sum(usd) AS total_usd, sum(comm_usd) AS commission_usd,
       date_diff('minute', min(ts), max(ts)) AS span_minutes
FROM momo_ok WHERE txn_type = 'cash_in'
GROUP BY agent_id, wallet_id, d
HAVING n_txns >= {p.split_min_txns}
   AND sum(comm_usd) - least(greatest({p.commission_rate} * sum(usd), {p.commission_min_usd}), {p.commission_max_usd})
       >= {p.split_min_excess_usd}
ORDER BY agent_id, wallet_id, d"""
    ids_sql = f"""WITH batches AS ({batches_sql})
SELECT m.agent_id, m.wallet_id, m.d, m.txn_id, m.usd, m.comm_usd
FROM momo_ok m JOIN batches b ON b.agent_id = m.agent_id AND b.wallet_id = m.wallet_id AND b.d = m.d
WHERE m.txn_type = 'cash_in' ORDER BY m.txn_id"""
    return batches_sql, ids_sql, query(con, batches_sql), query(con, ids_sql)


def _circular(con, p: Params):
    sql = f"""SELECT i.agent_id, i.wallet_id, i.txn_id AS in_id, o.txn_id AS out_id, i.usd, i.comm_usd + o.comm_usd AS pair_commission_usd
FROM momo_ok i JOIN momo_ok o
  ON o.agent_id = i.agent_id AND o.wallet_id = i.wallet_id AND o.txn_type = 'cash_out'
 AND o.ts > i.ts AND o.ts <= i.ts + INTERVAL {p.circular_window_minutes} MINUTE
 AND abs(o.usd / i.usd - 1) < 0.01
WHERE i.txn_type = 'cash_in' ORDER BY i.agent_id, i.wallet_id, i.txn_id"""
    return sql, query(con, sql)


def detect(con, p: Params) -> list:
    out = []
    b_sql, i_sql, batches, txns = _split(con, p)
    for agent, g in batches.groupby("agent_id", sort=True):
        if len(g) < p.split_min_batches:
            continue
        t = txns[txns["agent_id"] == agent]
        should = np.clip(p.commission_rate * g["total_usd"], p.commission_min_usd, p.commission_max_usd).sum()
        out.append(Finding("", LEAK, t["txn_id"].tolist(), g["commission_usd"].sum() - should, round(min(0.99, 0.85 + 0.01 * len(g)), 2), {
            "queries": [b_sql, i_sql], "sample_rows": sample_rows(g),
            "summary": {"agent_id": agent, "pattern": "split_transactions", "batches": len(g), "txns": len(t),
                        "avg_txn_usd": round(float(t["usd"].mean()), 2), "commission_paid_usd": round(float(g["commission_usd"].sum()), 2),
                        "commission_if_unsplit_usd": round(float(should), 2)},
        }))
    c_sql, pairs = _circular(con, p)
    per_wallet = pairs.groupby(["agent_id", "wallet_id"]).size().rename("pairs").reset_index()
    per_wallet = per_wallet[per_wallet["pairs"] >= p.circular_min_pairs_per_wallet]
    for agent, w in per_wallet.groupby("agent_id", sort=True):
        if len(w) < p.circular_min_wallets or w["pairs"].sum() < p.circular_min_pairs_per_agent:
            continue
        g = pairs[(pairs["agent_id"] == agent) & pairs["wallet_id"].isin(w["wallet_id"])]
        ids = sorted(set(g["in_id"]) | set(g["out_id"]))
        legs = txns_commission(con, ids)
        out.append(Finding("", LEAK, ids, legs, 0.9, {
            "queries": [c_sql], "sample_rows": sample_rows(g),
            "summary": {"agent_id": agent, "pattern": "circular_self_dealing", "wallets": len(w), "round_trips": int(w["pairs"].sum()),
                        "net_money_moved_usd": 0.0, "commission_paid_usd": round(float(legs), 2)},
        }))
    return number("C", out)


def txns_commission(con, ids: list) -> float:
    df = con.execute("SELECT sum(comm_usd) FROM momo_ok WHERE txn_id IN (SELECT unnest(?))", [ids]).fetchall()
    return float(df[0][0] or 0.0)
