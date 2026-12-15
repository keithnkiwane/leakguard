"""Deterministic offline provider: fills plain-English templates from the facts in the prompt. Same input -> same output."""
import json
import re

from .base import LLMResult


def _pct(x):
    return f"{100 * float(x):.0f}%"


def draft_from_context(ctx: dict) -> dict:
    f = ctx["finding"]
    s = f.get("summary", {})
    lt, loss = f["leak_type"], f["estimated_loss_usd"]
    if lt == "unbilled_usage":
        title = f"Unbilled usage in mediation file {s.get('mediation_file')}"
        cause = (f"{s.get('unbilled')} of {s.get('cdrs_in_file')} usage records ({_pct(s.get('unbilled_share', 0))}) in mediation file "
                 f"{s.get('mediation_file')} never reached billing, while other files from the same period billed normally. "
                 "A whole file going missing, rather than scattered records, usually means the file was rejected or skipped by the "
                 "mediation-to-billing load (for example a validation error or a failed job that was never re-run).")
        steps = [f"Check the mediation-to-billing load logs for {s.get('mediation_file')} and find the rejection reason.",
                 "Re-process the file through rating using the original event dates.",
                 f"Charge or bill the recovered usage where policy allows (about {loss:.2f} USD at plan rates).",
                 "Add a daily control: every mediation file must have a matching billing load count."]
    elif lt == "misrating":
        same_plan = s.get("plan_expected") in s.get("plan_applied", [])
        title = (f"Subscriber {s.get('sub_id')} rated at the wrong rate on its own plan" if same_plan
                 else f"Subscriber {s.get('sub_id')} rated on the wrong plan")
        cause = (f"{s.get('records')} usage records for subscriber {s.get('sub_id')} between {s.get('first_day')} and {s.get('last_day')} "
                 f"were rated on the correct plan ({s.get('plan_expected')}) but at a rate that differs from that plan's rate card. "
                 "This points to a rate-table error in the rating engine for this plan, not to random errors. "
                 f"Result: {s.get('direction')}.") if same_plan else (f"{s.get('records')} usage records for subscriber {s.get('sub_id')} between {s.get('first_day')} and {s.get('last_day')} "
                 f"were rated on {', '.join(s.get('plan_applied', []))} although the customer is on {s.get('plan_expected')}. "
                 "The applied rates match another tariff exactly, which points to a plan change that billing did not pick up "
                 f"(or a stale product mapping), not to random errors. Result: {s.get('direction')}.")
        steps = ["Confirm the customer's plan history in CRM and the plan used by the rating engine for this period.",
                 "Fix the subscriber's rating plan mapping and check for other subscribers migrated in the same batch.",
                 "Re-rate the affected records; bill the difference or refund the customer, depending on direction.",
                 "Add a control comparing applied rate vs plan rate on every rated record."]
    elif lt == "prepaid_mismatch":
        title = f"Prepaid balance deductions differ from rated usage for {s.get('sub_id')}"
        cause = (f"For {s.get('records')} events between {s.get('first_day')} and {s.get('last_day')}, subscriber {s.get('sub_id')}'s "
                 f"balance was reduced by about {s.get('median_deducted_over_billed')}x the rated amount. A consistent ratio over a "
                 "window points to a charging (OCS) tariff or bundle configuration problem for this subscriber, not to rounding. "
                 f"Result: {s.get('direction')}.")
        steps = ["Compare the online charging tariff and bundle configuration for this subscriber with the rating engine.",
                 "Correct the charging configuration and check other subscribers on the same charging node or bundle.",
                 "Adjust the balance (debit the shortfall or refund the overcharge) per policy.",
                 "Add a daily deduction-vs-rated reconciliation per subscriber."]
    elif lt == "interconnect_bypass":
        title = f"Suspected SIM-box: {s.get('sub_id')}"
        cause = (f"SIM {s.get('sub_id')} made {s.get('calls')} short calls ({s.get('minutes')} minutes) to {s.get('unique_numbers')} "
                 f"different numbers over {s.get('suspicious_days')} days (about {s.get('avg_calls_per_day')} calls a day). Normal users "
                 "call a small circle of numbers. This is the classic SIM-box pattern: international calls terminated locally through "
                 "retail SIMs so the international termination fee is never paid.")
        steps = ["Suspend the SIM pending investigation.", "Check device (IMEI) and cell-site data for other SIMs in the same box.",
                 "Trace the sales channel that issued the SIM and review its other activations.",
                 "Share the case with the interconnect and fraud teams for partner claims and regulator reporting."]
    elif lt == "float_mismatch":
        title = f"Unbacked float top-up for agent {s.get('agent_id')}"
        cause = (f"The e-money ledger credited agent {s.get('agent_id')} with a float top-up of {s.get('ledger_usd')} USD, but the trust "
                 f"bank account shows {s.get('bank_usd')} USD for it ({s.get('kind')}). Timing (T+1) and exchange-rate noise were already "
                 "allowed for, so e-money was issued without full cash backing.")
        steps = ["Ask the bank for proof of deposit for this top-up reference.",
                 "If unbacked, reverse or freeze the unbacked e-money on the agent's float.",
                 "Review the top-up approval workflow (maker-checker) for the staff who credited it.",
                 "Run the ledger-vs-bank match daily before float is released."]
    else:
        split = s.get("pattern") == "split_transactions"
        title = f"Commission abuse by agent {s.get('agent_id')} ({'split transactions' if split else 'circular self-dealing'})"
        if split:
            cause = (f"Agent {s.get('agent_id')} processed {s.get('txns')} cash-ins in {s.get('batches')} bursts where one wallet deposited "
                     f"many small amounts (average {s.get('avg_txn_usd')} USD) within minutes. Splitting a deposit earns the per-transaction "
                     f"commission floor many times: {s.get('commission_paid_usd')} USD paid versus {s.get('commission_if_unsplit_usd')} USD if unsplit.")
        else:
            cause = (f"{s.get('wallets')} wallets made {s.get('round_trips')} round trips at agent {s.get('agent_id')}: cash in, then cash out "
                     "of the same amount within an hour. No money really moved; the only effect is commission "
                     f"({s.get('commission_paid_usd')} USD), which suggests the agent controls these wallets.")
        steps = ["Hold the agent's pending commission payout.", "Review the flagged transactions and the wallets' KYC links to the agent.",
                 "Claw back the excess commission per the agent contract.",
                 "Add commission rules: cap per wallet per day and no commission on same-amount round trips."]
    return {"title": title, "root_cause": cause, "steps": steps}


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9_.-]+", text.lower()) if len(w) >= 4 or any(c.isdigit() for c in w)}


def judge_from_context(ctx: dict) -> dict:
    """Offline stand-in for an LLM judge: share of the ground-truth note's key tokens that the ticket repeats."""
    t = ctx["ticket"]
    notes = _tokens(ctx["ground_truth_notes"])
    said = _tokens(f"{t['title']} {t['root_cause']}")
    overlap = len(notes & said) / max(len(notes), 1)
    steps = json.loads(t["steps_json"]) if isinstance(t["steps_json"], str) else t["steps_json"]
    return {"root_cause_correct": overlap >= 0.3, "actionable": len(steps) >= 3 and bool(t.get("owner_team")),
            "reason": f"token overlap with known cause {overlap:.2f}"}


class MockProvider:
    name = "mock"

    def __init__(self, model: str | None = None):
        self.model = model or "mock-template-v1"

    def complete(self, system: str, user: str) -> LLMResult:
        if "JUDGE_JSON:" in user:
            return LLMResult(json.dumps(judge_from_context(json.loads(user.split("JUDGE_JSON:", 1)[1])), sort_keys=True), self.name, self.model)
        ctx = json.loads(user.split("CONTEXT_JSON:", 1)[1])
        return LLMResult(json.dumps(draft_from_context(ctx), sort_keys=True), self.name, self.model)
