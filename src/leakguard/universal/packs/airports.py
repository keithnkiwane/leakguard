"""Airports pack (SYNTHETIC). Counterparties are airlines, concessionaires and handling customers."""
from ..core import Rule

NAME = "airports"
TITLE = "Airports"
SUMMARY = "Aeronautical fees not billed, concession revenue share under-reported, ground handling under-billed or unpaid."
MAPPING = {
    "agreements": "Airline tariff (landing per tonne, parking per hour, passenger fee per pax), concession contracts (revenue-share %), handling rate cards",
    "events": "Movements and stands from ops systems (qty = tonnes / hours / pax); concession sales: 'reported' by tenant vs 'measured' by airport POS feed",
    "charges": "Invoices raised to airlines and handlers",
    "settlements": "Payments received",
}
RULES = [
    Rule("AIR-01", "Unbilled landing, parking and passenger fees", "unbilled", ["landing", "parking", "passenger_fee"], {"grace_days": 15},
         "Movement recorded by ops but never invoiced (missing flight link, ad-hoc / diverted flights)."),
    Rule("AIR-02", "Concession revenue-share under-reported", "share_underreport", ["concession_sales"], {"tolerance_pct": 0.02},
         "Tenant-reported monthly sales below the airport's own POS / footfall measurement."),
    Rule("AIR-03", "Ground handling under-billed", "rate_mismatch", ["ground_handling"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05},
         "Turnarounds billed below the rate card (old rate card, wrong aircraft class)."),
    Rule("AIR-04", "Airline charges not collected", "uncollected", ["landing", "parking", "passenger_fee", "ground_handling"],
         {"grace_days": 15, "tolerance_pct": 0.01}, "Invoices past due plus grace with no or partial payment."),
]
AS_OF = "2026-06-29"   # fixed review date for the SYNTHETIC sample

SPEC = {
    "name": NAME, "seed": 4202, "days": 180, "counterparties": 12, "cp_prefix": "AL-",
    "items": {
        "landing": {"basis": "per_unit", "rate": (6, 12), "per_day": 0.6, "qty": (20, 300), "value": (0, 0), "bill_delay": (1, 10)},
        "parking": {"basis": "per_unit", "rate": (20, 60), "per_day": 0.3, "qty": (1, 12), "value": (0, 0), "bill_delay": (1, 10)},
        "passenger_fee": {"basis": "per_unit", "rate": (8, 25), "per_day": 0.6, "qty": (20, 250), "value": (0, 0), "bill_delay": (1, 10)},
        "ground_handling": {"basis": "per_unit", "rate": (400, 1500), "per_day": 0.4, "qty": (1, 1), "value": (0, 0), "bill_delay": (1, 10)},
        "concession_sales": {"basis": "pct_of_value", "rate": (0.08, 0.2), "monthly_share": True, "value": (20000, 250000)},
    },
    "noise": {"exempt_no_charge": 0.005, "off_book_discount": 0.005, "small_discount": 0.03, "approved_waiver": 0.0, "bank_fee_short": 0.05},
    "leak_rates": {"AIR-01": 0.02, "AIR-02": 0.12, "AIR-03": 0.04, "AIR-04": 0.03},
    "rate_cut": (0.003, 0.3),
}


def generate():
    """Labeled SYNTHETIC sample (needs pandas/numpy; the live API only reads the pre-generated CSVs)."""
    from ..generate import generate as _generate
    return _generate(SPEC, RULES)
