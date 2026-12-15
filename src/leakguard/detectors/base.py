"""Shared pieces for the deterministic detectors. No LLM, and nothing here reads the ground-truth file.

Every detector works on a DuckDB connection holding the Phase 1 tables and returns a list of Finding.
"""
import json
from dataclasses import asdict, dataclass, field

import pandas as pd


@dataclass
class Params:
    """Thresholds. Defaults are tuned by reasoning about the noise, not by looking at ground truth."""
    lag_days: int = 4                 # CDRs ingested in the last N days may still be waiting for rating (pending tail)
    unbilled_min_missing: int = 20    # a mediation file needs this many unbilled CDRs ...
    unbilled_min_share: float = 0.25  # ... and at least this share of its CDRs to be flagged
    rate_tolerance: float = 0.01      # misrating: applied rate differs from plan rate by more than 1%
    deduction_tolerance: float = 0.02  # prepaid: deduction differs from billed amount by more than 2%
    # SIM-box: a SIM-day is scored on 4 behavioural signals; volume alone is never enough (call centres have volume)
    simbox_min_calls_per_day: int = 20     # gate: outgoing voice calls on the day
    simbox_min_unique_ratio: float = 0.5   # signal 1: distinct called numbers / calls
    simbox_min_distinct: int = 15          # signal 2: distinct called numbers on the day (call centres reuse a few)
    simbox_min_night_share: float = 0.15   # signal 3: share of calls 00:00-05:59 (boxes run 24/7; people sleep)
    simbox_min_voice_share: float = 0.9    # signal 4: voice share of all events (boxes send no SMS, use no data)
    simbox_min_score: int = 3              # signals needed for a suspicious day
    simbox_min_days: int = 3
    lost_usd_per_min: float = 0.08    # unpaid international termination fee per bypassed minute (business assumption)
    float_lag_days: int = 3           # top-ups newer than this may still be settling at the bank
    float_tolerance: float = 0.02     # bank amount within 2% of the ledger amount = matched (fx / rounding noise)
    split_min_txns: int = 5           # cash-ins by one wallet at one agent within one day (24h, not a short burst)
    split_min_excess_usd: float = 0.01  # commission paid minus commission on the unsplit total: any farming counts
    split_min_batches: int = 2        # an agent needs repeated split batches (one-offs happen)
    commission_rate: float = 0.005    # commission plan: rate, floor and cap (a known business rule)
    commission_min_usd: float = 0.05
    commission_max_usd: float = 1.00
    circular_window_minutes: int = 720   # cash-out of the same amount within 12h
    circular_min_pairs_per_wallet: int = 2
    circular_min_wallets: int = 2
    circular_min_pairs_per_agent: int = 6


@dataclass
class Finding:
    id: str
    leak_type: str
    affected_ids: list
    estimated_loss_usd: float
    confidence: float
    evidence: dict = field(default_factory=dict)   # {"queries": [...], "sample_rows": [...], "summary": {...}}

    def to_dict(self) -> dict:
        d = asdict(self)
        d["estimated_loss_usd"] = round(float(d["estimated_loss_usd"]), 4)
        return d


VIEWS = [
    # de-duplicated mediation records (the first copy wins)
    """CREATE OR REPLACE TEMP VIEW cdr_u AS
       SELECT * EXCLUDE (rn) FROM (SELECT *, row_number() OVER (PARTITION BY cdr_id ORDER BY ingested_ts) AS rn FROM cdrs) WHERE rn = 1""",
    "CREATE OR REPLACE TEMP VIEW as_of AS SELECT max(ingested_ts) AS ts FROM cdrs",
    # every unique CDR priced from the customer's plan, promotion-aware: what it SHOULD cost, in USD
    """CREATE OR REPLACE TEMP VIEW priced_cdr AS
       SELECT *, qty * exp_rate_usd AS exp_usd FROM (
         SELECT c.cdr_id, c.sub_id, CAST(c.start_ts AS DATE) AS d, c.start_ts, c.ingested_ts, c.mediation_file, c.event_type,
                c.duration_sec, c.b_number, s.plan_id, s.sub_type, s.currency,
                CASE c.event_type WHEN 'voice' THEN ceil(c.duration_sec / 60.0) WHEN 'sms' THEN 1.0 ELSE coalesce(c.data_mb, 0) END AS qty,
                rp.rate_usd * (1 - coalesce(pr.discount, 0)) AS exp_rate_usd
         FROM cdr_u c
         JOIN subscribers s ON s.sub_id = c.sub_id
         JOIN rate_plans rp ON rp.plan_id = s.plan_id AND rp.event_type = c.event_type
         LEFT JOIN promotions pr ON pr.plan_id = s.plan_id AND pr.event_type = c.event_type
              AND CAST(c.start_ts AS DATE) BETWEEN CAST(pr.start_date AS DATE) AND CAST(pr.end_date AS DATE))""",
    # completed mobile money transactions, de-duplicated, normalised to USD with the exchange-rate table
    """CREATE OR REPLACE TEMP VIEW momo_ok AS
       SELECT m.txn_id, m.ts, CAST(m.ts AS DATE) AS d, m.txn_type, m.wallet_id, m.agent_id,
              m.amount / CASE WHEN m.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS usd,
              m.agent_commission / CASE WHEN m.currency = 'LRD' THEN fx.usd_to_lrd ELSE 1 END AS comm_usd
       FROM (SELECT *, row_number() OVER (PARTITION BY txn_id ORDER BY ts) AS rn FROM momo_transactions) m
       JOIN exchange_rates fx ON fx.rate_date = CAST(m.ts AS DATE)
       WHERE m.rn = 1 AND m.status = 'completed'""",
]


def prepare(con) -> None:
    for v in VIEWS:
        con.execute(v)


def query(con, sql: str) -> pd.DataFrame:
    return con.execute(sql).df()


def sample_rows(df: pd.DataFrame, n: int = 5) -> list:
    return json.loads(df.head(n).to_json(orient="records", date_format="iso"))


def number(code: str, findings: list) -> list:
    """Give findings stable ids F-<code>-0001... in the order they were produced (detectors sort first)."""
    for i, f in enumerate(findings, 1):
        f.id = f"F-{code}-{i:04d}"
    return findings
