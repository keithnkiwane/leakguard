"""Universal leakage engine: one domain-agnostic core (expected vs actual value across agreements -> events ->
charges -> settlements) plus pluggable industry packs. All data is SYNTHETIC."""
from .core import RULE_KINDS, Rule, run_pack
from .packs import PACKS

__all__ = ["RULE_KINDS", "Rule", "run_pack", "PACKS"]
