"""Industry packs. Each pack = canonical-table mapping (items + agreements), rule config, synthetic spec."""
from . import airports, banking, construction, telecom

PACKS = {"telecom": telecom, "banking": banking, "airports": airports, "construction": construction}
UNIVERSAL_PACKS = PACKS  # every pack runs on the universal core (telecom also has the richer offline pipeline)
