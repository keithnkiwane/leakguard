"""Generic SYNTHETIC ledger generator shared by the industry packs.

It simulates agreements -> events -> charges -> settlements with realistic NOISE that must NOT be flagged (billing
delays inside the grace period, cent rounding, small discounts under tolerance, approved waivers, late-but-paid
invoices, measurement noise), then injects LEAKS for each rule and writes one ground-truth row per leaked record.
Two noise types are deliberately INDISTINGUISHABLE from leaks with the data given (legitimate exemptions and
off-book negotiated discounts that are not recorded), so precision is not 100% either - a real system needs that data.
Some injected leaks are deliberately subtle (inside tolerance or inside the grace period) so recall is not 100%."""
import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd

BASE = date(2026, 1, 1)


def rng_for(seed, name):
    return np.random.default_rng([int(seed), zlib.crc32(name.encode())])


def generate(spec: dict, rules: list):
    seed, days = spec["seed"], spec["days"]
    r = rng_for(seed, spec["name"])
    cps = [f"{spec['cp_prefix']}{i:03d}" for i in range(1, spec["counterparties"] + 1)]
    agreements, events, charges, settlements, gt = [], [], [], [], []
    rate_of = {}
    for cp in cps:
        for item, it in spec["items"].items():
            rate = round(float(r.uniform(*it["rate"])), 6)
            rate_of[(cp, item)] = (it["basis"], rate)
            agreements.append({"agreement_id": f"AG-{cp}-{item}", "counterparty": cp, "item": item, "basis": it["basis"], "rate": rate})

    def expected(cp, item, qty, value):
        basis, rate = rate_of[(cp, item)]
        return qty * rate if basis == "per_unit" else value * rate if basis == "pct_of_value" else value * (1 + rate)

    ne = nc = 0
    for item, it in spec["items"].items():
        if it.get("monthly_share"):
            continue
        for cp in cps:
            for d in range(days):
                for _ in range(r.poisson(it["per_day"])):
                    ne += 1
                    qty = int(r.integers(it["qty"][0], it["qty"][1] + 1))
                    value = round(float(r.uniform(*it["value"])), 2)
                    eid = f"E{ne:07d}"
                    ts = BASE + timedelta(days=d)
                    events.append({"event_id": eid, "ts": ts, "counterparty": cp, "item": item, "qty": qty, "value": value, "source": "system"})
                    exp = expected(cp, item, qty, value)
                    lo, hi = it.get("bill_delay", (0, 10))
                    cts = ts + timedelta(days=int(r.integers(lo, hi + 1)))
                    if (BASE + timedelta(days=days - 1) - cts).days < 0:
                        continue  # not billed yet: normal pipeline delay at the end of the period (NOISE, inside grace)
                    if r.random() < spec["noise"].get("exempt_no_charge", 0):
                        continue  # legitimately free (exemption / bundled) but the exemption is NOT in the data: rules will flag it
                    amount = round(exp, 2)
                    if r.random() < spec["noise"].get("off_book_discount", 0):
                        amount = round(exp * (1 - r.uniform(0.02, 0.1)), 2)  # real negotiated discount missing from agreements
                    elif r.random() < spec["noise"]["small_discount"]:
                        amount = round(exp * (1 - r.uniform(0, 0.008)), 2)   # under the 1% tolerance
                    status, approver = "billed", None
                    if it.get("waivable") and r.random() < spec["noise"]["approved_waiver"]:
                        status, approver = "waived", "ops.manager"
                    nc += 1
                    cid = f"C{nc:07d}"
                    due = cts + timedelta(days=it.get("due_days", 30))
                    charges.append({"charge_id": cid, "event_id": eid, "counterparty": cp, "item": item, "ts": cts, "due_ts": due,
                                    "amount": amount, "status": status, "approved_by": approver})
                    if status == "billed":
                        pay_ts = due + timedelta(days=int(r.integers(-10, 11)))
                        paid = amount if r.random() > spec["noise"]["bank_fee_short"] else round(amount * (1 - r.uniform(0, 0.005)), 2)
                        if (BASE + timedelta(days=days - 1) - pay_ts).days >= 0:
                            settlements.append({"settlement_id": f"S{nc:07d}", "charge_id": cid, "ts": pay_ts, "amount": paid})
    # monthly self-reported revenue (e.g. concession sales) vs an independent measurement
    for item, it in spec["items"].items():
        if not it.get("monthly_share"):
            continue
        for cp in cps:
            for m in range(days // 30):
                ts = BASE + timedelta(days=30 * m)
                measured = round(float(r.uniform(*it["value"])), 2)
                reported = round(measured * (1 + r.uniform(-0.01, 0.01)), 2)   # measurement noise under 2% tolerance
                for src, v in (("measured", measured), ("reported", reported)):
                    ne += 1
                    events.append({"event_id": f"E{ne:07d}", "ts": ts, "counterparty": cp, "item": item, "qty": 1, "value": v, "source": src})

    ev = pd.DataFrame(events)
    ch = pd.DataFrame(charges)
    st = pd.DataFrame(settlements, columns=["settlement_id", "charge_id", "ts", "amount"])
    ev_idx = ev.set_index("event_id")
    last = BASE + timedelta(days=days - 1)

    for rule in rules:
        lr = rng_for(seed, "leak-" + rule.id)
        rate = spec["leak_rates"][rule.id]
        p = rule.params
        if rule.kind in ("unbilled", "rate_mismatch", "unapproved_waiver", "uncollected", "billing_lag"):
            pool = ch[(ch["item"].isin(rule.items)) & (ch["status"] == "billed") & (~ch["charge_id"].isin([g["_charge"] for g in gt]))]
            if rule.kind == "uncollected":
                pool = pool[pool["due_ts"] <= last - timedelta(days=5)]
            n = max(1, int(round(rate * len(pool))))
            pick = pool.sample(n=min(n, len(pool)), random_state=int(lr.integers(1 << 31)))
            for idx, c in pick.iterrows():
                e = ev_idx.loc[c["event_id"]]
                exp = expected(c["counterparty"], c["item"], e["qty"], e["value"])
                if rule.kind == "unbilled":
                    ch.loc[idx, "status"] = "DROP"
                    loss, rid = exp, c["event_id"]
                elif rule.kind == "rate_mismatch":
                    new = round(exp * (1 - lr.uniform(*spec["rate_cut"])), 2)
                    ch.loc[idx, "amount"] = new
                    st.loc[st["charge_id"] == c["charge_id"], "amount"] = new
                    loss, rid = exp - new, c["charge_id"]
                elif rule.kind == "unapproved_waiver":
                    ch.loc[idx, ["status", "approved_by"]] = ["waived", None]
                    st = st[st["charge_id"] != c["charge_id"]]
                    loss, rid = exp, c["charge_id"]
                elif rule.kind == "uncollected":
                    frac = 0.0 if lr.random() < 0.6 else float(lr.uniform(0.2, 0.995))
                    st = st[st["charge_id"] != c["charge_id"]]
                    if frac > 0:
                        st = pd.concat([st, pd.DataFrame([{"settlement_id": "S" + c["charge_id"][1:], "charge_id": c["charge_id"],
                                                            "ts": c["due_ts"], "amount": round(c["amount"] * frac, 2)}])])
                    loss, rid = c["amount"] - round(c["amount"] * frac, 2), c["charge_id"]
                else:  # billing_lag
                    lag = int(lr.integers(p["max_days"] - 3, p["max_days"] + 90))
                    new_ts = e["ts"] + timedelta(days=lag)
                    if new_ts > last:
                        continue
                    ch.loc[idx, ["ts", "due_ts"]] = [new_ts, new_ts + timedelta(days=30)]
                    loss = c["amount"] * p["annual_cost_of_capital"] * max(lag - p["max_days"], 0) / 365.0
                    rid = c["charge_id"]
                    if loss <= 0:
                        continue  # inside the allowed window: not a leak by definition
                gt.append({"rule_id": rule.id, "leak_type": rule.id, "affected_ids": rid, "true_loss_usd": round(float(loss), 4),
                           "counterparty": c["counterparty"], "_charge": c["charge_id"]})
        elif rule.kind == "share_underreport":
            pool = ev[(ev["item"].isin(rule.items)) & (ev["source"] == "reported")]
            n = max(1, int(round(rate * len(pool))))
            pick = pool.sample(n=min(n, len(pool)), random_state=int(lr.integers(1 << 31)))
            for idx, e in pick.iterrows():
                m = ev[(ev["counterparty"] == e["counterparty"]) & (ev["item"] == e["item"]) & (ev["ts"] == e["ts"]) & (ev["source"] == "measured")].iloc[0]
                new = round(m["value"] * (1 - lr.uniform(0.01, 0.2)), 2)
                ev.loc[idx, "value"] = new
                _, srate = rate_of[(e["counterparty"], e["item"])]
                gt.append({"rule_id": rule.id, "leak_type": rule.id, "affected_ids": e["event_id"],
                           "true_loss_usd": round((m["value"] - new) * srate, 4), "counterparty": e["counterparty"], "_charge": None})
    dropped = ch.loc[ch["status"] == "DROP", "charge_id"]
    st = st[~st["charge_id"].isin(dropped)]
    ch = ch[ch["status"] != "DROP"]
    gtdf = pd.DataFrame(gt, columns=["rule_id", "leak_type", "affected_ids", "true_loss_usd", "counterparty", "_charge"]).drop(columns="_charge")
    for df in (ev, ch, st):
        for col in ("ts", "due_ts"):
            if col in df:
                df[col] = pd.to_datetime(df[col])
    ch["approved_by"] = ch["approved_by"].astype(object)
    tables = {"agreements": pd.DataFrame(agreements), "events": ev.reset_index(drop=True),
              "charges": ch.reset_index(drop=True), "settlements": st.reset_index(drop=True)}
    return tables, gtdf.reset_index(drop=True)
