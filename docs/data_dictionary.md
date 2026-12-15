# Data dictionary (SYNTHETIC data, fictional operator "Mano Telecom")

Money columns carry their own `currency` (USD or LRD). Convert with `exchange_rates` (LRD per USD, by date). Prepaid LRD customers are billed in LRD; postpaid in USD.

| Table | Grain | Key columns |
|---|---|---|
| subscribers | one per subscriber | sub_id, msisdn, plan_id, sub_type (prepaid/postpaid), currency, wallet_id (null = no mobile money), region, activation_date |
| agents | one per mobile money agent | agent_id, agent_wallet_id, region, settlement_currency |
| rate_plans | plan x event type | plan_id, event_type (voice/sms/data), unit, rate_usd |
| promotions | one per legit promo | promo_id, plan_id, event_type, start_date, end_date, discount |
| exchange_rates | one per day | rate_date, usd_to_lrd |
| cdrs | one per mediation record (**may contain duplicate cdr_id**) | cdr_id, sub_id, event_type, start_ts, duration_sec, data_mb, b_number (called number, nullable), switch_id, mediation_file, ingested_ts |
| billing_records | one per rated CDR | bill_id, cdr_id, plan_id_applied, billed_qty, rate_applied_usd (per unit, after promo), amount, currency, fx_rate (nullable), rated_ts, billing_date |
| prepaid_deductions | one per prepaid CDR charged to balance | deduction_id, cdr_id, ts, amount, currency, balance_bucket (nullable) |
| payments | top-ups and postpaid bill payments (**retries can duplicate payment_id**) | payment_id, sub_id, ts, amount, currency, channel (nullable), momo_txn_id |
| momo_transactions | one per mobile money txn (**callback retries can duplicate txn_id**) | txn_id, ts, txn_type, wallet_id, counterparty_id, agent_id, amount, currency, fee, agent_commission, status |
| agent_float_ledger | e-money side, one row per float movement | entry_id, agent_id, ts, entry_type (cash_in/cash_out/float_topup), ref_id, float_delta_usd, balance_after_usd |
| bank_ledger | trust-account deposits for agent float top-ups | bank_txn_id, value_date, ref_id (nullable), agent_id, amount, currency |

Commission rule: `max(0.5% of amount, 0.05 USD)` capped at 1 USD, paid on every completed cash-in / cash-out.

## ground_truth.csv

One row per injected incident. **Detectors must never read this file** - only evals do.

| Column | Meaning |
|---|---|
| leak_id | e.g. LG-U-0001 (U unbilled, M misrating, P prepaid, B bypass, F float, C commission) |
| leak_type | unbilled_usage, misrating, prepaid_mismatch, interconnect_bypass, float_mismatch, commission_abuse |
| entity_type | what affected_ids refers to: cdr, bill, deduction, txn, topup (agent_float_ledger.ref_id) |
| primary_entity | the mediation file / subscriber / agent the incident is about |
| n_affected, affected_ids | record count and ';'-joined ids |
| true_loss_usd | exact money lost (or customer overcharge exposure) computed at injection time |
| injected_on, last_seen_on | first and last day of the incident |
| notes | how the incident was made |

Each record belongs to at most one leak (leak types never overlap).
