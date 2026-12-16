"""Telecom pack: the original LeakGuard pipeline (Mano Telecom, SYNTHETIC). It keeps its own richer schema
(CDRs, rating, prepaid, mobile money) and detectors in leakguard.detectors; this module only registers it with
the universal engine and maps it onto the canonical ledger chain.

RULES below are the canonical-table version that runs live in the universal engine (and on uploaded CSVs).
RULES_INFO describes the six richer detectors of the full pipeline (SIM-box scoring, commission abuse, etc.), which
run offline from the repo on the telecom schema and are NOT part of the live API."""
from ..core import Rule
NAME = "telecom"
TITLE = "Telecom billing"
SUMMARY = ("Unbilled usage, mis-rated usage, credits without approval and unpaid interconnect invoices (live engine). "
           "SIM-box, prepaid, agent float and commission detectors run in the offline full pipeline.")
MAPPING = {
    "agreements": "Subscriber tariff plans; interconnect termination rates agreed with other carriers",
    "events": "CDRs from the switch (subscriber usage); interconnect termination volumes per carrier",
    "charges": "Billing records to subscribers; termination invoices to other carriers",
    "settlements": "Payments received (mainly from other carriers for interconnect)",
}
MOBILE_MONEY_NOTE = ("Agent float vs bank ledger mismatches and agent commission abuse are mobile-money checks. They compare "
                     "agent float top-ups with bank deposits and look for structuring and circular transfers between wallets, "
                     "which do not map onto the four-table billing chain without hacks. They stay in the offline full pipeline "
                     "(/packs/telecom-full) and are not part of this live pack.")
RULES_INFO = [
    {"id": "unbilled_usage", "name": "Unbilled usage", "kind": "unbilled", "logic": "Switch CDR with no billing record after grace (incl. duplicates/partials)."},
    {"id": "interconnect_bypass", "name": "Interconnect bypass (SIM box)", "kind": "pattern score", "logic": "Score on high outbound/low inbound, many distinct callees, fixed cell, short calls."},
    {"id": "misrating", "name": "Mis-rating", "kind": "rate_mismatch", "logic": "Billed amount below re-rated amount from the tariff plan."},
    {"id": "prepaid_mismatch", "name": "Prepaid mismatch", "kind": "rate_mismatch", "logic": "Prepaid balance deduction below rated usage."},
    {"id": "float_mismatch", "name": "Agent float mismatch", "kind": "uncollected", "logic": "Agent float top-up not matched by cash received."},
    {"id": "commission_abuse", "name": "Commission abuse", "kind": "pattern", "logic": "Structuring (split deposits) and 12h circular transfers generating excess commission."},
]

RULES = [
    Rule("TEL-01", "Unbilled usage", "unbilled", ["voice_min", "data_mb", "sms"], {"grace_days": 4},
         "Usage record (CDR) from the switch never reached billing (lost mediation file, failed rating)."),
    Rule("TEL-02", "Mis-rated usage", "rate_mismatch", ["voice_min", "data_mb", "sms"], {"tolerance_pct": 0.01, "tolerance_abs": 0.05},
         "Usage billed below the subscriber's tariff (wrong plan, expired promo still applied)."),
    Rule("TEL-03", "Credits / waivers without approval", "unapproved_waiver", ["voice_min", "data_mb", "sms"], {},
         "Charge credited back by care or billing staff with no named approver."),
    Rule("TEL-04", "Interconnect / wholesale not collected", "uncollected", ["interconnect_termination"],
         {"grace_days": 15, "tolerance_pct": 0.01}, "Termination invoices to other carriers past due and unpaid or short-paid."),
]
AS_OF = "2026-04-30"   # fixed review date for the SYNTHETIC sample (= last day of the generated period)

SPEC = {
    "name": NAME, "seed": 4404, "days": 120, "counterparties": 25, "cp_prefix": "SUB-",
    "items": {
        "voice_min": {"basis": "per_unit", "rate": (0.02, 0.08), "per_day": 0.6, "qty": (1, 60), "value": (0, 0), "bill_delay": (0, 3), "waivable": True},
        "data_mb": {"basis": "per_unit", "rate": (0.005, 0.02), "per_day": 0.4, "qty": (50, 3000), "value": (0, 0), "bill_delay": (0, 3), "waivable": True},
        "sms": {"basis": "per_unit", "rate": (0.01, 0.04), "per_day": 0.3, "qty": (1, 20), "value": (0, 0), "bill_delay": (0, 3), "waivable": True},
        "interconnect_termination": {"cp_prefix": "CARRIER-", "counterparties": 8,
                                     "basis": "per_unit", "rate": (0.01, 0.05), "per_day": 0.1, "qty": (5000, 60000), "value": (0, 0), "bill_delay": (1, 10)},
    },
    "noise": {"exempt_no_charge": 0.005, "off_book_discount": 0.005, "small_discount": 0.03, "approved_waiver": 0.01, "bank_fee_short": 0.05},
    "leak_rates": {"TEL-01": 0.02, "TEL-02": 0.02, "TEL-03": 0.01, "TEL-04": 0.05},
    "rate_cut": (0.003, 0.5),
}


def generate():
    """Labeled SYNTHETIC sample for the canonical telecom rules."""
    from ..generate import generate as _generate
    return _generate(SPEC, RULES)
