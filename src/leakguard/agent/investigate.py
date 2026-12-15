"""The investigation agent. For one finding it:
 (a) pulls evidence through the read-only tools (every call audited),
 (b)+(c) asks the LLM for a plain-English root cause, title and fix steps (the LLM never decides whether it is a leak),
 (d) sets priority, owner team and estimated recovery deterministically, and saves a DRAFT ticket."""
import json
import re

from ..mcp.tools import ReadOnlyTools, ToolError

SYSTEM = ("You are a telecom revenue-assurance analyst. A deterministic detector has ALREADY confirmed this finding; do not "
          "question or re-decide it. Using only the facts given, explain the most likely root cause in plain English (3-4 sentences) "
          "and propose 3-5 concrete fix steps. Reply with JSON only: {\"title\": str, \"root_cause\": str, \"steps\": [str]}.")

OWNER = {
    "unbilled_usage": "Billing Operations (mediation-to-billing interface)",
    "misrating": "Billing Configuration / Product Catalogue",
    "prepaid_mismatch": "Online Charging (OCS) team",
    "interconnect_bypass": "Fraud Management + Interconnect",
    "float_mismatch": "Mobile Money Finance (trust account reconciliation)",
    "commission_abuse": "Mobile Money Risk + Agent Network",
}
# share of the estimated loss we expect to get back (assumptions, documented in docs/agent.md)
RECOVERY = {
    "unbilled_usage": (0.8, "re-rate and bill the usage; some customers churn or dispute"),
    "misrating": (0.5, "re-rate; under-charges partly billable, over-charges become refunds"),
    "prepaid_mismatch": (0.3, "balance adjustments; small amounts often written off"),
    "interconnect_bypass": (0.0, "past bypass is not recoverable; blocking stops future loss"),
    "float_mismatch": (0.9, "bank claim or reversal of unbacked e-money"),
    "commission_abuse": (0.7, "claw back from pending and future commission"),
}
PRIORITY_BANDS = [(100.0, "P1"), (25.0, "P2"), (5.0, "P3"), (0.0, "P4")]


def priority(loss_usd: float) -> str:
    """Deterministic: money at stake only."""
    for floor, p in PRIORITY_BANDS:
        if loss_usd >= floor:
            return p
    return "P4"


def _parse(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    if not d or not isinstance(d.get("root_cause"), str) or not isinstance(d.get("steps"), list):
        return None
    return {"title": str(d.get("title") or "")[:200], "root_cause": d["root_cause"][:2000], "steps": [str(s)[:400] for s in d["steps"][:8]]}


class Investigator:
    def __init__(self, tools: ReadOnlyTools, llm, audit, store, run_id: str):
        self.tools, self.llm, self.audit, self.store, self.run_id = tools, llm, audit, store, run_id

    def tool(self, finding_id, name, args):
        try:
            out = self.tools.call(name, args)
        except ToolError as e:
            out = {"error": str(e)}
        self.audit.append(run_id=self.run_id, finding_id=finding_id, event="tool_call", tool=name, input=args, output=out)
        return out

    def finding_ids(self, top: int | None = None) -> list:
        sql = "SELECT id FROM findings ORDER BY estimated_loss_usd DESC, id" + (f" LIMIT {int(top)}" if top else "")
        return [r[0] for r in self.tools.con.execute(sql).fetchall()]

    def gather(self, fid: str) -> dict:
        f = self.tool(fid, "get_finding", {"finding_id": fid})
        ctx = {"finding": f, "evidence": self.tool(fid, "get_evidence_rows", {"finding_id": fid, "limit": 10})}
        s = f.get("summary", {})
        if s.get("sub_id"):
            ctx["subscriber"] = self.tool(fid, "get_subscriber_summary", {"sub_id": s["sub_id"]})
            plan = ctx["subscriber"].get("subscriber", {}).get("plan_id")
            if plan and f["leak_type"] in ("misrating", "prepaid_mismatch"):
                ctx["rate_plan"] = self.tool(fid, "get_rate_plan", {"plan_id": plan})
        if s.get("agent_id"):
            ctx["agent"] = self.tool(fid, "get_agent_summary", {"agent_id": s["agent_id"]})
        m = re.search(r"\d{4}-\d{2}-\d{2}", s.get("mediation_file") or s.get("first_day") or "")
        if m:
            ctx["recon_day"] = self.tool(fid, "get_recon_day", {"day": m.group(0)})
        return ctx

    def process(self, fid: str) -> dict:
        ctx = self.gather(fid)
        f = ctx["finding"]
        prompt = "CONTEXT_JSON:\n" + json.dumps(ctx, sort_keys=True, default=str)
        res = self.llm.complete(SYSTEM, prompt)
        self.audit.append(run_id=self.run_id, finding_id=fid, event="llm_call", input={"system": SYSTEM, "prompt_chars": len(prompt)},
                          output=res.text, provider=res.provider, model=res.model)
        draft = _parse(res.text)
        if draft is None:                                  # unusable LLM output: fall back to the deterministic template
            from ..llm.mock import draft_from_context
            draft = draft_from_context(ctx)
            self.audit.append(run_id=self.run_id, finding_id=fid, event="llm_output_rejected", output=res.text[:400],
                              provider=res.provider, model=res.model)
        loss = float(f["estimated_loss_usd"])
        share, basis = RECOVERY[f["leak_type"]]
        return self.store.create_draft({
            "ticket_id": f"TKT-{self.run_id}-{fid}", "run_id": self.run_id, "finding_id": fid,
            "priority": priority(loss), "leak_type": f["leak_type"], "owner_team": OWNER[f["leak_type"]],
            "title": draft["title"] or f"{f['leak_type']} finding {fid}", "root_cause": draft["root_cause"],
            "steps_json": json.dumps(draft["steps"]), "estimated_loss_usd": round(loss, 4),
            "estimated_recovery_usd": round(loss * share, 4), "recovery_basis": f"{int(share * 100)}% - {basis}",
            "evidence_refs_json": json.dumps({"tools": sorted(k for k in ctx), "sample_ids": f.get("first_affected_ids", [])[:5]}),
            "provider": res.provider, "model": res.model,
        })
