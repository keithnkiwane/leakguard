"""Phase 4 (v1) versions of the SIM-box and commission detectors, kept verbatim (commit ebac7bb) only so the evals can
show a before/after against the Phase 4b versions in leakguard.detectors. Not used by the product."""
from dataclasses import asdict
from types import SimpleNamespace

from leakguard.detectors.base import Params, prepare

from . import commission_abuse_v1, interconnect_bypass_v1

V1_PARAMS = {
    "simbox_min_calls_per_day": 100, "simbox_max_avg_seconds": 45.0, "simbox_min_unique_ratio": 0.8, "simbox_min_days": 3,
    "split_min_txns": 10, "split_max_hours": 3.0, "circular_window_minutes": 60, "circular_min_pairs_per_wallet": 3,
    "circular_min_wallets": 2, "circular_min_pairs_per_agent": 10,
}


def run_v1(con) -> dict:
    """{leak_type: [finding dicts]} from the v1 detectors."""
    p = SimpleNamespace(**{**asdict(Params()), **V1_PARAMS})
    prepare(con)
    return {mod.LEAK: [f.to_dict() for f in mod.detect(con, p)] for mod in (interconnect_bypass_v1, commission_abuse_v1)}
