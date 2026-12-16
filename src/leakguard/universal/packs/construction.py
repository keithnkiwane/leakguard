"""Construction pack (SYNTHETIC). Counterparties are projects / clients of a contractor."""
from ..core import Rule

NAME = "construction"
TITLE = "Construction"
SUMMARY = "Approved change orders and T&M hours never invoiced, materials billed without markup, retention never collected, slow progress billing."
MAPPING = {
    "agreements": "Contract: T&M hourly rate, materials markup %, change-order pricing, retention terms",
    "events": "Approved change orders (qty x unit price), timesheets (hours), materials receipts (cost in value), retention release dates, completed milestones",
    "charges": "Progress claims / invoices to the client",
    "settlements": "Client payments",
}
RULES = [
    Rule("CON-01", "Unbilled change orders", "unbilled", ["change_order"], {"grace_days": 30},
         "Signed change order never added to a progress claim."),
    Rule("CON-02", "Unbilled T&M hours", "unbilled", ["tm_hours"], {"grace_days": 30},
         "Approved timesheet hours never invoiced."),
    Rule("CON-03", "Retention not collected", "uncollected", ["retention_release"], {"grace_days": 30, "tolerance_pct": 0.01},
         "Retention became due at practical completion but was never (fully) paid."),
    Rule("CON-04", "Materials markup missed", "rate_mismatch", ["materials"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05},
         "Materials passed through at cost or with less than the contract markup."),
    Rule("CON-05", "Progress billing lag", "billing_lag", ["progress_milestone"], {"max_days": 30, "annual_cost_of_capital": 0.12},
         "Milestone completed but claimed more than 30 days later: cash tied up; loss = financing cost at an ASSUMED 12%/yr."),
]
AS_OF = "2026-08-28"   # fixed review date for the SYNTHETIC sample

SPEC = {
    "name": NAME, "seed": 4303, "days": 240, "counterparties": 15, "cp_prefix": "PRJ-",
    "items": {
        "change_order": {"basis": "per_unit", "rate": (500, 5000), "per_day": 0.05, "qty": (1, 6), "value": (0, 0), "bill_delay": (5, 28)},
        "tm_hours": {"basis": "per_unit", "rate": (45, 120), "per_day": 0.3, "qty": (4, 40), "value": (0, 0), "bill_delay": (5, 28)},
        "materials": {"basis": "cost_plus", "rate": (0.08, 0.2), "per_day": 0.25, "qty": (1, 1), "value": (200, 15000), "bill_delay": (5, 28)},
        "retention_release": {"basis": "pct_of_value", "rate": (0.05, 0.1), "per_day": 0.01, "qty": (1, 1), "value": (50000, 400000), "bill_delay": (0, 5), "due_days": 30},
        "progress_milestone": {"basis": "pct_of_value", "rate": (1, 1), "per_day": 0.06, "qty": (1, 1), "value": (10000, 120000), "bill_delay": (0, 25)},
    },
    "noise": {"exempt_no_charge": 0.005, "off_book_discount": 0.005, "small_discount": 0.03, "approved_waiver": 0.0, "bank_fee_short": 0.05},
    "leak_rates": {"CON-01": 0.06, "CON-02": 0.04, "CON-03": 0.15, "CON-04": 0.05, "CON-05": 0.1},
    "rate_cut": (0.003, 0.17),
}


def generate():
    """Labeled SYNTHETIC sample (needs pandas/numpy; the live API only reads the pre-generated CSVs)."""
    from ..generate import generate as _generate
    return _generate(SPEC, RULES)
