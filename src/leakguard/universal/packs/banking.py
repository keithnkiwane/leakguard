"""Banking pack (SYNTHETIC). Counterparties are customer accounts; items are fee, interest and FX lines."""
from ..core import Rule

NAME = "banking"
TITLE = "Banking"
SUMMARY = "Fees, interest and FX income that a bank earned on paper but never posted, waived, or under-charged."
MAPPING = {
    "agreements": "Account tariff / fee schedule / loan rate / FX spread agreed with the customer",
    "events": "Fee triggers (overdraft, wire, dormancy month), monthly loan balance (value), FX conversion notional (value)",
    "charges": "Fee postings, interest postings, FX spread booked; status 'waived' = fee reversal",
    "settlements": "Not used by these rules (fees are debited directly)",
}
RULES = [
    Rule("BNK-01", "Unapplied fees", "unbilled", ["overdraft_fee", "wire_fee"], {"grace_days": 5},
         "Fee trigger fired (overdraft, outgoing wire) but no fee was posted."),
    Rule("BNK-02", "Waived fees without approval", "unapproved_waiver", ["overdraft_fee", "wire_fee", "dormancy_fee"], {},
         "Fee reversed by staff with no named approver."),
    Rule("BNK-03", "Interest / rate mismatch", "rate_mismatch", ["loan_interest"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05},
         "Interest posted below balance x contracted monthly rate (stale rate table, wrong product code)."),
    Rule("BNK-04", "FX spread leak", "rate_mismatch", ["fx_conversion"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05},
         "FX conversion booked with a spread below the agreed spread (manual override, stale rate)."),
    Rule("BNK-05", "Dormant-account fees not charged", "unbilled", ["dormancy_fee"], {"grace_days": 5},
         "Account was dormant for the month but the dormancy fee was never posted."),
]
AS_OF = "2026-06-29"   # fixed review date for the SYNTHETIC sample

SPEC = {
    "name": NAME, "seed": 4101, "days": 180, "counterparties": 40, "cp_prefix": "ACC-",
    "items": {
        "overdraft_fee": {"basis": "per_unit", "rate": (15, 35), "per_day": 0.05, "qty": (1, 1), "value": (0, 0), "bill_delay": (0, 1), "waivable": True},
        "wire_fee": {"basis": "per_unit", "rate": (10, 25), "per_day": 0.08, "qty": (1, 1), "value": (0, 0), "bill_delay": (0, 1), "waivable": True},
        "dormancy_fee": {"basis": "per_unit", "rate": (2, 5), "per_day": 0.02, "qty": (1, 1), "value": (0, 0), "bill_delay": (0, 2), "waivable": True},
        "loan_interest": {"basis": "pct_of_value", "rate": (0.008, 0.02), "per_day": 0.033, "qty": (1, 1), "value": (2000, 50000), "bill_delay": (0, 1)},
        "fx_conversion": {"basis": "pct_of_value", "rate": (0.005, 0.025), "per_day": 0.1, "qty": (1, 1), "value": (100, 20000), "bill_delay": (0, 0)},
    },
    "noise": {"exempt_no_charge": 0.005, "off_book_discount": 0.005, "small_discount": 0.03, "approved_waiver": 0.04, "bank_fee_short": 0.0},
    "leak_rates": {"BNK-01": 0.03, "BNK-02": 0.02, "BNK-03": 0.04, "BNK-04": 0.03, "BNK-05": 0.05},
    "rate_cut": (0.003, 0.4),
}


def generate():
    """Labeled SYNTHETIC sample (needs pandas/numpy; the live API only reads the pre-generated CSVs)."""
    from ..generate import generate as _generate
    return _generate(SPEC, RULES)
