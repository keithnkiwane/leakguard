"""Reference data: rate plans, promotions (legit discounts = noise), exchange rates."""
import numpy as np
import pandas as pd

# plan_id, name, type, voice USD/min, sms USD/msg, data USD/MB
PLANS = [
    ("PP_BASIC", "Prepaid Basic", "prepaid", 0.060, 0.020, 0.0060),
    ("PP_PLUS", "Prepaid Plus", "prepaid", 0.045, 0.015, 0.0045),
    ("PP_DATA", "Prepaid Data", "prepaid", 0.070, 0.025, 0.0030),
    ("PO_STD", "Postpaid Standard", "postpaid", 0.040, 0.012, 0.0040),
    ("PO_BIZ", "Postpaid Business", "postpaid", 0.030, 0.010, 0.0035),
]
PLAN_IDS = np.array([p[0] for p in PLANS], dtype=object)
PLAN_GROUPS = {"prepaid": [0, 1, 2], "postpaid": [3, 4]}
EVENTS = ["voice", "sms", "data"]
UNITS = ["minute", "sms", "mb"]
RATE = np.array([[p[3], p[4], p[5]] for p in PLANS])      # shape (plans, events)
REGIONS = np.array(["Montserrado", "Margibi", "Nimba", "Bong", "Grand Bassa", "Lofa"], dtype=object)

# plan index, event index, start fraction, end fraction, discount
PROMO_DEFS = [
    ("PR_DATA_BOOST", 0, 2, 0.22, 0.29, 0.50),
    ("PR_VOICE_WKND", 1, 0, 0.50, 0.57, 0.30),
    ("PR_SMS_HALF", 3, 1, 0.78, 0.85, 0.50),
]


def promos(days: int) -> list[tuple]:
    out = []
    for pid, p, e, a, b, disc in PROMO_DEFS:
        d0 = int(days * a)
        out.append((pid, p, e, d0, max(d0, int(days * b)), disc))
    return out


def rate_plans_table(start_date: str) -> pd.DataFrame:
    rows = []
    for p in PLANS:
        for e, (ev, unit) in enumerate(zip(EVENTS, UNITS)):
            rows.append((p[0], p[1], p[2], ev, unit, p[3 + e], start_date))
    return pd.DataFrame(rows, columns=["plan_id", "plan_name", "sub_type", "event_type", "unit", "rate_usd", "effective_from"])


def promotions_table(ctx) -> pd.DataFrame:
    rows = [(pid, PLAN_IDS[p], EVENTS[e], ctx.date_of(d0), ctx.date_of(d1), disc)
            for pid, p, e, d0, d1, disc in promos(ctx.days)]
    return pd.DataFrame(rows, columns=["promo_id", "plan_id", "event_type", "start_date", "end_date", "discount"])


def exchange_rates_table(ctx) -> pd.DataFrame:
    n = len(ctx.fx)
    return pd.DataFrame({"rate_date": ctx.ts(np.arange(n) * 86400), "usd_to_lrd": ctx.fx})
