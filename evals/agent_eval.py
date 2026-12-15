"""Agent evaluation on a sample of findings.

Root cause correct (deterministic): the ticket must state the mechanism recorded in the matched ground-truth incident's
notes (e.g. the right mediation file; wrong plan vs a rate-table error; under vs over and the ratio; split vs circular).
A finding that matches no incident counts as wrong (nothing real to explain).
Actionable (deterministic rubric, all four needed): owner team right for the true leak type; >= 3 concrete steps;
has an amount (estimated loss and recovery); references evidence (sample ids + the subscriber/agent/file named).
LLM judge: same ticket + ground-truth notes sent through the provider layer (mock heuristic by default)."""
import json
import random
import re
import tempfile

from evals.metrics import ENTITY_OF
from leakguard.agent.__main__ import open_state
from leakguard.agent.investigate import OWNER, Investigator
from leakguard.llm import get_provider
from leakguard.mcp.tools import ReadOnlyTools

JUDGE_SYSTEM = ("You grade revenue-assurance tickets against the known cause. Reply with JSON only: "
                "{\"root_cause_correct\": bool, \"actionable\": bool, \"reason\": str}.")


def sample_ids(con, n_top: int, n_rand: int, seed: int = 0) -> list:
    ids = [r[0] for r in con.execute("SELECT id FROM findings ORDER BY estimated_loss_usd DESC, id").fetchall()]
    top, rest = ids[:n_top], ids[n_top:]
    return top + sorted(random.Random(seed).sample(rest, min(n_rand, len(rest))))


def _ratio(text, pat):
    m = re.search(pat, text)
    return float(m.group(1)) if m else None


def mechanism_ok(gt: dict | None, ticket: dict) -> bool:
    if gt is None or ticket["leak_type"] != gt["leak_type"]:
        return False
    rc, notes, lt = f"{ticket['title']} {ticket['root_cause']}", gt["notes"], gt["leak_type"]
    if lt == "unbilled_usage":
        return gt["primary_entity"] in rc and "never reached billing" in rc
    if lt == "misrating":
        if ("under-rated" if "under-rated" in notes else "over-rated") not in rc:
            return False
        m = re.search(r"Billed on (\S+) instead of (\S+?);", notes)
        if m:
            return m.group(1) in rc and m.group(2) in rc
        return "rate" in rc and "another tariff" not in rc and "plan change" not in rc   # rate-table error on the right plan
    if lt == "prepaid_mismatch":
        direction = "under-deduction" if "under-deduction" in notes else "over-deduction"
        want, got = _ratio(notes, r"at ([\d.]+)x"), _ratio(rc, r"about ([\d.]+)x")
        return direction in rc and want is not None and got is not None and abs(want - got) <= 0.05
    if lt == "interconnect_bypass":
        return "SIM-box" in rc and gt["primary_entity"] in rc
    if lt == "float_mismatch":
        missing = "no matching bank deposit" in notes
        return gt["primary_entity"] in rc and (("no bank deposit found" in rc) if missing else ("less than" in rc))
    if lt == "commission_abuse":
        return gt["primary_entity"] in rc and (("split" in rc.lower()) if notes.startswith("split") else ("round trips" in rc))
    return False


def actionable(gt: dict | None, ticket: dict) -> dict:
    lt = gt["leak_type"] if gt else ticket["leak_type"]
    refs = json.loads(ticket["evidence_refs_json"] or "{}")
    entity = gt["primary_entity"] if gt else ""
    checks = {
        "owner_team": ticket["owner_team"] == OWNER[lt],
        "steps": len([s for s in json.loads(ticket["steps_json"]) if len(s.split()) >= 4]) >= 3,
        "amount": (ticket["estimated_loss_usd"] or 0) > 0 and ticket["estimated_recovery_usd"] is not None,
        "evidence": bool(refs.get("sample_ids")) and (not entity or entity in f"{ticket['title']} {ticket['root_cause']}"),
    }
    checks["all"] = all(checks.values())
    return checks


def evaluate(db_path, gt, n_top=200, n_rand=200, judge_provider=None) -> dict:
    gt_by_id = {}
    for r in gt.to_dict("records"):
        for i in r["affected_ids"].split(";"):
            gt_by_id[(r["entity_type"], i)] = r
    tools = ReadOnlyTools(db_path)
    ids = sample_ids(tools.con, n_top, n_rand)
    affected = dict(tools.con.execute("SELECT id, affected_ids FROM findings WHERE id IN (SELECT unnest(?))", [ids]).fetchall())
    with tempfile.TemporaryDirectory() as tmp:
        audit, store = open_state(tmp)
        inv = Investigator(tools, get_provider("mock"), audit, store, "EVAL")
        tickets = [inv.process(fid) for fid in ids]
        audit.con.close()
    tools.con.close()
    judge = get_provider(judge_provider)
    rows = []
    for t in tickets:
        hits = {}
        for i in affected[t["finding_id"]]:
            g = gt_by_id.get((ENTITY_OF[t["leak_type"]], i))
            if g:
                n, _ = hits.get(g["leak_id"], (0, g))
                hits[g["leak_id"]] = (n + 1, g)
        match = max(hits.values(), key=lambda x: x[0])[1] if hits else None
        act = actionable(match, t)
        prompt = "JUDGE_JSON:\n" + json.dumps({"ticket": {k: t[k] for k in ("title", "root_cause", "steps_json", "owner_team")},
                                                "ground_truth_notes": match["notes"] if match else "no injected leak matches this finding"})
        res = judge.complete(JUDGE_SYSTEM, prompt)
        try:
            jv = json.loads(re.search(r"\{.*\}", res.text, re.S).group(0))
        except Exception:
            jv = {}
        rows.append({"leak_type": t["leak_type"], "matched": match is not None, "root_cause_ok": mechanism_ok(match, t),
                     "actionable": act["all"], **{f"rubric_{k}": v for k, v in act.items() if k != "all"},
                     "judge_root_cause_ok": bool(jv.get("root_cause_correct")), "judge_actionable": bool(jv.get("actionable")),
                     "judge": f"{res.provider}/{res.model}"})
    return {"rows": rows, "sampled": len(ids)}
