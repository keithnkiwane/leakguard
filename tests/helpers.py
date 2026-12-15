"""Tiny hand-made databases for detector unit tests (SYNTHETIC rows only)."""
import duckdb

from leakguard.datagen.reference import rate_plans_table

DDL = [
    "CREATE TABLE subscribers (sub_id VARCHAR, msisdn VARCHAR, plan_id VARCHAR, sub_type VARCHAR, currency VARCHAR, wallet_id VARCHAR, region VARCHAR, activation_date DATE)",
    "CREATE TABLE cdrs (cdr_id VARCHAR, sub_id VARCHAR, msisdn VARCHAR, event_type VARCHAR, start_ts TIMESTAMP, duration_sec BIGINT, data_mb DOUBLE, b_number BIGINT, switch_id VARCHAR, mediation_file VARCHAR, ingested_ts TIMESTAMP)",
    "CREATE TABLE billing_records (bill_id VARCHAR, cdr_id VARCHAR, sub_id VARCHAR, plan_id_applied VARCHAR, billed_qty DOUBLE, rate_applied_usd DOUBLE, amount DOUBLE, currency VARCHAR, fx_rate DOUBLE, rated_ts TIMESTAMP, billing_date DATE)",
    "CREATE TABLE prepaid_deductions (deduction_id VARCHAR, sub_id VARCHAR, cdr_id VARCHAR, ts TIMESTAMP, amount DOUBLE, currency VARCHAR, balance_bucket VARCHAR)",
    "CREATE TABLE payments (payment_id VARCHAR, sub_id VARCHAR, ts TIMESTAMP, amount DOUBLE, currency VARCHAR, channel VARCHAR, momo_txn_id VARCHAR)",
    "CREATE TABLE momo_transactions (txn_id VARCHAR, ts TIMESTAMP, txn_type VARCHAR, wallet_id VARCHAR, counterparty_id VARCHAR, agent_id VARCHAR, amount DOUBLE, currency VARCHAR, fee DOUBLE, agent_commission DOUBLE, status VARCHAR)",
    "CREATE TABLE agent_float_ledger (entry_id VARCHAR, agent_id VARCHAR, ts TIMESTAMP, entry_type VARCHAR, ref_id VARCHAR, float_delta_usd DOUBLE, balance_after_usd DOUBLE)",
    "CREATE TABLE bank_ledger (bank_txn_id VARCHAR, value_date DATE, ref_id VARCHAR, agent_id VARCHAR, amount DOUBLE, currency VARCHAR, bank_account VARCHAR)",
    "CREATE TABLE rate_plans (plan_id VARCHAR, plan_name VARCHAR, sub_type VARCHAR, event_type VARCHAR, unit VARCHAR, rate_usd DOUBLE, effective_from VARCHAR)",
    "CREATE TABLE promotions (promo_id VARCHAR, plan_id VARCHAR, event_type VARCHAR, start_date VARCHAR, end_date VARCHAR, discount DOUBLE)",
    "CREATE TABLE exchange_rates (rate_date DATE, usd_to_lrd DOUBLE)",
]
VOICE = {"PP_BASIC": 0.060, "PP_PLUS": 0.045}      # USD per minute


class DB:
    def __init__(self, days: int = 30):
        self.con = duckdb.connect()
        for d in DDL:
            self.con.execute(d)
        rp = rate_plans_table("2026-06-01")
        self.con.register("_rp", rp)
        self.con.execute("INSERT INTO rate_plans SELECT * FROM _rp")
        self.con.unregister("_rp")
        self.con.execute(f"INSERT INTO exchange_rates SELECT DATE '2026-06-01' + to_days(CAST(i AS INTEGER)), 200.0 FROM range({days}) t(i)")
        self.sub("S1")

    def ins(self, table, *rows):
        self.con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", list(rows))

    def sub(self, sub_id, plan="PP_BASIC", cur="USD", wallet=None):
        self.ins("subscribers", (sub_id, "23177" + sub_id, plan, "prepaid" if plan.startswith("PP") else "postpaid", cur, wallet, "R", "2026-01-01"))

    def cdr(self, cdr_id, start, dur=60, sub="S1", ev="voice", b=23177000001, file="F1", ingest=None, mb=None):
        ingest = ingest or start
        self.ins("cdrs", (cdr_id, sub, "x", ev, start, dur, mb, b, "SW1", file, ingest))

    def bill(self, cdr_id, qty=1.0, rate=0.06, sub="S1", plan="PP_BASIC", cur="USD", fx=None, amount=None):
        if amount is None:
            amount = qty * rate * (200.0 if cur == "LRD" else 1.0)
        self.ins("billing_records", ("B" + cdr_id, cdr_id, sub, plan, qty, rate, amount, cur, fx, "2026-06-10 00:00:00", "2026-06-10"))

    def ded(self, cdr_id, amount, sub="S1", cur="USD", ts="2026-06-05 10:00:00"):
        self.ins("prepaid_deductions", ("D" + cdr_id, sub, cdr_id, ts, amount, cur, "main"))

    def marker(self, ts="2026-06-20 12:00:00"):
        """A billed CDR late in the window: sets 'as of' so earlier CDRs are outside the lag window."""
        self.cdr("MARK", ts, ingest=ts)
        self.bill("MARK")
