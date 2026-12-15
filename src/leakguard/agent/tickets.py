"""Fix tickets. Lifecycle: draft -> approved -> sent, or draft -> rejected. Only a named human can approve or reject,
and send() refuses anything that is not approved. 'Sent' means appended to a local outbox file; nothing leaves the machine."""
import json
from datetime import datetime, timezone

COLS = ["ticket_id", "run_id", "finding_id", "status", "priority", "leak_type", "owner_team", "title", "root_cause", "steps_json",
        "estimated_loss_usd", "estimated_recovery_usd", "recovery_basis", "evidence_refs_json", "provider", "model", "created_ts",
        "decided_by", "decided_ts", "decision_note", "sent_ts"]
MACHINE_ACTORS = {"", "agent", "llm", "system", "mcp-client"}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TicketError(PermissionError):
    pass


class TicketStore:
    def __init__(self, con, audit, outbox_path):
        self.con, self.audit, self.outbox = con, audit, outbox_path
        self.con.execute("CREATE TABLE IF NOT EXISTS tickets (ticket_id VARCHAR PRIMARY KEY, run_id VARCHAR, finding_id VARCHAR, "
                         "status VARCHAR, priority VARCHAR, leak_type VARCHAR, owner_team VARCHAR, title VARCHAR, root_cause VARCHAR, "
                         "steps_json VARCHAR, estimated_loss_usd DOUBLE, estimated_recovery_usd DOUBLE, recovery_basis VARCHAR, "
                         "evidence_refs_json VARCHAR, provider VARCHAR, model VARCHAR, created_ts VARCHAR, decided_by VARCHAR, "
                         "decided_ts VARCHAR, decision_note VARCHAR, sent_ts VARCHAR)")

    def create_draft(self, t: dict) -> dict:
        t = {**{c: None for c in COLS}, **t, "status": "draft", "created_ts": _now()}
        self.con.execute(f"INSERT INTO tickets VALUES ({','.join('?' * len(COLS))})", [t[c] for c in COLS])
        self.audit.append(run_id=t["run_id"], finding_id=t["finding_id"], event="ticket_drafted", input={"ticket_id": t["ticket_id"]},
                          output={k: t[k] for k in ("ticket_id", "priority", "title", "estimated_loss_usd")},
                          provider=t["provider"], model=t["model"])
        return t

    def get(self, ticket_id: str) -> dict:
        rows = self.con.execute(f"SELECT {', '.join(COLS)} FROM tickets WHERE ticket_id = ?", [ticket_id]).fetchall()
        if not rows:
            raise TicketError(f"ticket {ticket_id} not found")
        return dict(zip(COLS, rows[0]))

    def list(self, status: str | None = None) -> list:
        sql = f"SELECT {', '.join(COLS)} FROM tickets" + (" WHERE status = ?" if status else "") + " ORDER BY estimated_loss_usd DESC, ticket_id"
        return [dict(zip(COLS, r)) for r in self.con.execute(sql, [status] if status else []).fetchall()]

    def _decide(self, ticket_id, by, note, new_status, event):
        if not by or by.strip().lower() in MACHINE_ACTORS:
            raise TicketError("a named human reviewer is required")
        t = self.get(ticket_id)
        if t["status"] != "draft":
            raise TicketError(f"ticket {ticket_id} is {t['status']}, only drafts can be decided")
        self.con.execute("UPDATE tickets SET status = ?, decided_by = ?, decided_ts = ?, decision_note = ? WHERE ticket_id = ?",
                         [new_status, by, _now(), note, ticket_id])
        self.audit.append(run_id=t["run_id"], finding_id=t["finding_id"], actor=by, event=event,
                          input={"ticket_id": ticket_id, "note": note}, output={"status": new_status})
        return self.get(ticket_id)

    def approve(self, ticket_id, by, note=""):
        return self._decide(ticket_id, by, note, "approved", "ticket_approved")

    def reject(self, ticket_id, by, note=""):
        return self._decide(ticket_id, by, note, "rejected", "ticket_rejected")

    def send(self, ticket_id, by):
        t = self.get(ticket_id)
        if t["status"] != "approved":
            self.audit.append(run_id=t["run_id"], finding_id=t["finding_id"], actor=by or "unknown", event="ticket_send_refused",
                              input={"ticket_id": ticket_id}, output={"status": t["status"]})
            raise TicketError(f"ticket {ticket_id} is {t['status']}; it must be approved by a human before it can be sent")
        ts = _now()
        with open(self.outbox, "a") as f:                     # local outbox only, no external call
            f.write(json.dumps({**t, "status": "sent", "sent_ts": ts}, default=str) + "\n")
        self.con.execute("UPDATE tickets SET status = 'sent', sent_ts = ? WHERE ticket_id = ?", [ts, ticket_id])
        self.audit.append(run_id=t["run_id"], finding_id=t["finding_id"], actor=by, event="ticket_sent",
                          input={"ticket_id": ticket_id}, output={"outbox": str(self.outbox)})
        return self.get(ticket_id)
