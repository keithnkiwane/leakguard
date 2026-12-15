# Noise vs leaks (SYNTHETIC data)

Detectors in Phase 2 must tell real leaks from normal operational mess. The noise below is generated on purpose and is **never** written to ground_truth.csv. Rates are in `config/default.toml` under `[noise]`.

| Noise (not a leak) | Why it is normal | Looks like which leak |
|---|---|---|
| Duplicate CDRs (0.5%) | Mediation re-emits records; billing de-duplicates | inflated counts |
| Late CDRs (2%, 1-3 days) and late rating (3%) | Records arrive / are rated later but are billed | unbilled usage |
| Pending tail | CDRs ingested or rated in the last ~1-2 days of the window are not billed yet | unbilled usage |
| Missing called number, fx_rate, balance bucket, payment channel | Dirty source systems | any rule that needs the field |
| Promotions (3 windows) | Legit discounted rates in `promotions` | misrating |
| LRD rounding / daily fx moves | LRD rounded to 2 decimals, rates move daily | prepaid mismatch, misrating |
| Heavy call-centre lines (0.3% of subs, 20-60 events/day, 3 contacts) | Many calls, few unique numbers | SIM-box |
| Busy market agents (10%, 4x volume) | High volume = high legit commission | commission abuse |
| Failed mobile money txns (1.5%) | Failed, no commission, no float movement | float / commission |
| Bank value date T+1 (15%) and LRD fx jitter (+-0.3%) | Timing and conversion differences that clear | float mismatch |
| Bank narrative missing (1%) | Amount, agent and date still match | float mismatch |
| Duplicate payments (0.3%) and momo txns (0.2%) | Gateway retries | payment gaps |

## The six leaks (injected at known rates)

1. **unbilled_usage** - whole mediation files whose CDRs never reach billing (and are never charged to a prepaid balance).
2. **misrating** - a subscriber rated on the wrong plan for a window (under- or over-rated). Prepaid balance follows the wrong rate, so it is not also a deduction mismatch.
3. **prepaid_mismatch** - balance reduced at 0.5-0.9x (under) or 1.1-1.4x (over) of the rated usage for a window.
4. **interconnect_bypass** - SIM-box SIMs: 150-400 short calls a day to almost all-unique numbers, round the clock. Loss = minutes x 0.08 USD unpaid termination.
5. **float_mismatch** - e-money ledger credits a float top-up but the bank received 60-95% of it, or nothing.
6. **commission_abuse** - agents splitting large deposits into many small cash-ins (farming the 0.05 USD floor) or circular self-dealing through puppet wallets.

Over-rating and over-deduction are customer overcharges; `true_loss_usd` is the absolute money discrepancy and `notes` states the direction.
