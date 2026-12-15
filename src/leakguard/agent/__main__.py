"""python -m leakguard.agent run [--top N] | list [--status S] | approve ID --by NAME | reject ID --by NAME | send ID --by NAME | verify-audit"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from ..audit import AuditLog
from ..audit.log import state_connection
from .tickets import TicketError, TicketStore


def open_state(state_dir):
    con = state_connection(state_dir)
    audit = AuditLog(state_dir, con)
    return audit, TicketStore(con, audit, Path(state_dir) / "outbox.jsonl")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LeakGuard agent (SYNTHETIC data)")
    ap.add_argument("--state", default="data/agent", help="agent state folder (tickets, audit log, outbox)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--db", default="data/leakguard.duckdb"); r.add_argument("--top", type=int); r.add_argument("--provider")
    ls = sub.add_parser("list"); ls.add_argument("--status")
    for name in ("approve", "reject", "send"):
        p = sub.add_parser(name); p.add_argument("ticket_id"); p.add_argument("--by", required=True); p.add_argument("--note", default="")
    sub.add_parser("verify-audit")
    a = ap.parse_args(argv)
    audit, store = open_state(a.state)
    try:
        if a.cmd == "run":
            from ..llm import get_provider
            from ..mcp.tools import ReadOnlyTools
            from .investigate import Investigator
            run_id = "RUN" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            inv = Investigator(ReadOnlyTools(a.db), get_provider(a.provider), audit, store, run_id)
            t0 = time.time()
            ids = inv.finding_ids(a.top)
            audit.append(run_id=run_id, event="run_started", input={"top": a.top, "findings": len(ids)})
            tickets = [inv.process(fid) for fid in ids]
            audit.append(run_id=run_id, event="run_finished", output={"tickets": len(tickets)})
            by_p = {}
            for t in tickets:
                by_p[t["priority"]] = by_p.get(t["priority"], 0) + 1
            print(f"{run_id}: {len(tickets)} draft tickets in {time.time() - t0:.1f}s, by priority {dict(sorted(by_p.items()))}")
        elif a.cmd == "list":
            for t in store.list(a.status):
                print(f"{t['ticket_id']}  {t['status']:8s} {t['priority']}  {t['estimated_loss_usd']:>9.2f} USD  {t['title']}")
        elif a.cmd == "approve":
            print(json.dumps(store.approve(a.ticket_id, a.by, a.note), indent=1, default=str))
        elif a.cmd == "reject":
            print(json.dumps(store.reject(a.ticket_id, a.by, a.note), indent=1, default=str))
        elif a.cmd == "send":
            print(json.dumps(store.send(a.ticket_id, a.by), indent=1, default=str))
        elif a.cmd == "verify-audit":
            ok, msg = audit.verify()
            print(msg)
            return 0 if ok else 1
    except TicketError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
