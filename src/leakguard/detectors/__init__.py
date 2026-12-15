"""Phase 2: one deterministic detector module per leak type. detect_all() runs them all."""
from . import commission_abuse, float_mismatch, interconnect_bypass, misrating, prepaid_mismatch, unbilled
from .base import Finding, Params, prepare

DETECTORS = {
    "unbilled_usage": unbilled,
    "misrating": misrating,
    "prepaid_mismatch": prepaid_mismatch,
    "interconnect_bypass": interconnect_bypass,
    "float_mismatch": float_mismatch,
    "commission_abuse": commission_abuse,
}


def detect_all(con, params: Params | None = None) -> dict:
    """Returns {leak_type: [Finding, ...]}."""
    p = params or Params()
    prepare(con)
    return {name: mod.detect(con, p) for name, mod in DETECTORS.items()}
