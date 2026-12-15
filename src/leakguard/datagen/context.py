"""Run context: config, time axis, FX table, per-stage RNGs and the ground-truth collector."""
import numpy as np

from ..common import stage_rng


class Ctx:
    def __init__(self, cfg: dict):
        g = cfg["general"]
        self.cfg = cfg
        self.seed = g["seed"]
        self.days = g["days"]
        self.start = np.datetime64(g["start_date"] + "T00:00:00", "s")
        self.end_s = self.days * 86400           # seconds after start; records arriving later are not in the window
        self.gt: list[dict] = []
        self.counters: dict[str, int] = {}
        self.meta: dict = {}
        rng = self.rng("fx")
        walk = np.cumsum(rng.normal(0, g["usd_lrd_daily_vol"], self.days + 6))
        self.fx = np.round(g["usd_lrd_base"] * np.exp(walk), 2)   # LRD per USD, index = day offset

    def rng(self, name: str) -> np.random.Generator:
        return stage_rng(self.seed, name)

    def date_of(self, day: int) -> str:
        return str(self.start.astype("datetime64[D]") + np.timedelta64(int(day), "D"))

    def ts(self, secs):
        """Seconds after start -> datetime64[s]."""
        return self.start + np.asarray(secs, dtype="int64").astype("timedelta64[s]")

    def add_gt(self, code, leak_type, entity_type, primary, ids, loss_usd, day_first, day_last, notes):
        self.counters[code] = self.counters.get(code, 0) + 1
        ids = list(ids)
        self.gt.append({
            "leak_id": f"LG-{code}-{self.counters[code]:04d}",
            "leak_type": leak_type,
            "entity_type": entity_type,        # which table column affected_ids refers to
            "primary_entity": primary,         # subscriber / agent / mediation file the incident is about
            "n_affected": len(ids),
            "affected_ids": ";".join(map(str, ids)),
            "true_loss_usd": round(float(loss_usd), 4),
            "injected_on": self.date_of(day_first),
            "last_seen_on": self.date_of(day_last),
            "notes": notes,
        })
