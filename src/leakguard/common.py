"""Small helpers shared by the generator."""
import zlib

import numpy as np


def stage_rng(seed: int, name: str) -> np.random.Generator:
    """One independent, reproducible random stream per generator stage."""
    return np.random.default_rng([int(seed), zlib.crc32(name.encode())])


def n_from_rate(rate: float, population: int) -> int:
    """Number of injected incidents for a configured rate (at least 1 when rate > 0)."""
    return 0 if rate <= 0 else max(1, int(round(rate * population)))


def make_ids(prefix: str, n: int, width: int = 8) -> np.ndarray:
    return np.array([f"{prefix}{i:0{width}d}" for i in range(1, n + 1)], dtype=object)


def round_money(x, is_lrd):
    """USD to 4 decimals, LRD to 2 decimals."""
    return np.where(is_lrd, np.round(x, 2), np.round(x, 4))


def to_local(usd, is_lrd, fx):
    return round_money(usd * np.where(is_lrd, fx, 1.0), is_lrd)


def from_local(amount, is_lrd, fx):
    return amount / np.where(is_lrd, fx, 1.0)
