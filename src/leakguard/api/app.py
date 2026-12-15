"""FastAPI app. Read endpoints use the read-only findings DB; the one write endpoint (POST /approve) needs the
X-API-Key header (env LEAKGUARD_API_KEY) and only touches the agent state, through the same TicketStore and audit log
the CLI uses. All data is SYNTHETIC (Mano Telecom is fictional)."""
import hmac
import json
import os
import threading
from collections import Counter
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query

from ..agent.__main__ import open_state
from ..agent.investigate import priority
from ..agent.tickets import TicketError
from ..mcp.tools import ReadOnlyTools, ToolError
from .models import (ApproveRequest, ApproveResponse, Evidence, FindingDetail, FindingPage, FindingSummary, Metrics, Ticket)

NOTICE = "SYNTHETIC data. Mano Telecom is a fictional operator."
SORTS = {"loss_desc": ("estimated_loss_usd", True), "loss_asc": ("estimated_loss_usd", False), "confidence_desc": ("confidence", True)}
RECOVERED = ("approved", "sent")


def _ticket(t: dict) -> Ticket:
    return Ticket(**{k: t[k] for k in Ticket.model_fields if k in t and k not in ("steps", "evidence_refs")},
                  steps=json.loads(t["steps_json"] or "[]"), evidence_refs=json.loads(t["evidence_refs_json"] or "{}"))


def eval_summary(path: Path):
    """Compact view of evals/results.json: per dataset and leak type, baseline vs LeakGuard."""
    if not path.exists():
        return None
    raw = json.loads(path.read_text())
    keep = ("precision", "recall", "fpr", "caught_loss_pct", "true_loss_usd")
    out = {}
    for ds, r in raw.items():
        total = sum(m["true_loss_usd"] for m in r["leakguard"].values())
        out[ds] = {"total_true_loss_usd": round(total, 2)}
        for system in ("baseline", "leakguard"):
            out[ds][system] = {"by_leak_type": {lt: {k: m[k] for k in keep} for lt, m in r[system].items()},
                               "caught_loss_pct": sum((m["caught_loss_pct"] or 0) * m["true_loss_usd"] for m in r[system].values()) / total}
    return out


def create_app(db_path=None, state_dir=None, results_path=None, api_key=None) -> FastAPI:
    db_path = db_path or os.environ.get("LEAKGUARD_DB", "data/leakguard.duckdb")
    state_dir = state_dir or os.environ.get("LEAKGUARD_STATE", "data/agent")
    results_path = Path(results_path or os.environ.get("LEAKGUARD_RESULTS", "evals/results.json"))
    tools = ReadOnlyTools(db_path)                        # read-only engine connection: no write is possible
    audit, store = open_state(state_dir)                  # the only thing the API can write to
    lock = threading.Lock()                               # one DuckDB connection per file, shared across worker threads
    findings = tools.con.execute("SELECT id, leak_type, estimated_loss_usd, confidence, n_affected FROM findings").df().to_dict("records")

    app = FastAPI(title="LeakGuard API", version="0.5.0",
                  description=f"Revenue-leakage findings, fix tickets and human approval. {NOTICE}")

    def require_key(x_api_key: str | None = Header(default=None)):
        expected = api_key if api_key is not None else os.environ.get("LEAKGUARD_API_KEY", "")
        if not expected:
            raise HTTPException(503, "writes are disabled: LEAKGUARD_API_KEY is not set on the server")
        if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
            raise HTTPException(401, "missing or invalid X-API-Key")

    def joined() -> list:
        with lock:
            tickets = {t["finding_id"]: t for t in store.list()}
        rows = []
        for f in findings:
            t = tickets.get(f["id"])
            rows.append(FindingSummary(id=f["id"], leak_type=f["leak_type"], estimated_loss_usd=round(f["estimated_loss_usd"], 2),
                                       confidence=f["confidence"], n_affected=int(f["n_affected"]),
                                       priority=t["priority"] if t else priority(f["estimated_loss_usd"]),
                                       status=t["status"] if t else "no_ticket", ticket_id=t["ticket_id"] if t else None,
                                       title=t["title"] if t else None))
        return rows

    @app.get("/health", tags=["meta"])
    def health():
        return {"status": "ok", "findings": len(findings), "notice": NOTICE}

    @app.get("/findings", response_model=FindingPage, tags=["findings"])
    def list_findings(leak_type: str | None = None, priority: str | None = Query(default=None, pattern="^P[1-4]$"),
                      status: str | None = None, sort: str = Query(default="loss_desc", pattern="^(loss_desc|loss_asc|confidence_desc)$"),
                      limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
        rows = [r for r in joined() if (not leak_type or r.leak_type == leak_type) and (not priority or r.priority == priority)
                and (not status or r.status == status)]
        key, rev = SORTS[sort]
        rows.sort(key=lambda r: (getattr(r, key), r.id) if rev is False else (-getattr(r, key), r.id))
        return FindingPage(total=len(rows), limit=limit, offset=offset, items=rows[offset: offset + limit])

    @app.get("/findings/{finding_id}", response_model=FindingDetail, tags=["findings"])
    def get_finding(finding_id: str, evidence_rows: int = Query(default=10, ge=1, le=50)):
        summary = next((r for r in joined() if r.id == finding_id), None)
        if summary is None:
            raise HTTPException(404, f"finding {finding_id} not found")
        with lock:
            raw = tools.con.execute("SELECT evidence, affected_ids FROM findings WHERE id = ?", [finding_id]).fetchall()[0]
            try:
                src = tools.get_evidence_rows(finding_id, evidence_rows)
            except ToolError as e:
                raise HTTPException(404, str(e))
            ticket = _ticket(store.get(summary.ticket_id)) if summary.ticket_id else None
        ev = json.loads(raw[0])
        return FindingDetail(finding=summary, affected_ids_sample=list(raw[1])[:10], ticket=ticket,
                             evidence=Evidence(summary=ev.get("summary", {}), queries=ev.get("queries", []), sample_rows=ev.get("sample_rows", []),
                                               source_table=src["table"], source_rows=src["rows"], bank_rows=src.get("bank_rows", [])))

    @app.post("/approve", response_model=ApproveResponse, tags=["tickets"], dependencies=[Depends(require_key)])
    def approve(req: ApproveRequest):
        with lock:
            try:
                store.get(req.ticket_id)
            except TicketError:
                raise HTTPException(404, f"ticket {req.ticket_id} not found")
            try:
                decide = store.approve if req.decision == "approve" else store.reject
                t = decide(req.ticket_id, req.approver, req.note)
            except TicketError as e:
                code = 409 if "only drafts" in str(e) else 422
                raise HTTPException(code, str(e))
            ok, _ = audit.verify()
            n = len(audit.entries())
        return ApproveResponse(ticket=_ticket(t), audit_entries=n, audit_chain_ok=ok)

    @app.get("/metrics", response_model=Metrics, tags=["metrics"])
    def metrics():
        rows = joined()
        with lock:
            tickets = store.list()
        risk: Counter = Counter()
        for r in rows:
            risk[r.leak_type] += r.estimated_loss_usd
        return Metrics(synthetic_notice=NOTICE, findings_total=len(rows), money_at_risk_usd=round(sum(risk.values()), 2),
                       money_at_risk_by_leak_type={k: round(v, 2) for k, v in sorted(risk.items(), key=lambda kv: -kv[1])},
                       findings_by_leak_type=dict(Counter(r.leak_type for r in rows)),
                       findings_by_priority=dict(sorted(Counter(r.priority for r in rows).items())),
                       tickets_by_status=dict(Counter(t["status"] for t in tickets)),
                       recovered_to_date_usd=round(sum(t["estimated_recovery_usd"] for t in tickets if t["status"] in RECOVERED), 2),
                       pending_recovery_usd=round(sum(t["estimated_recovery_usd"] for t in tickets if t["status"] == "draft"), 2),
                       eval_summary=eval_summary(results_path))

    return app


def app_from_env() -> FastAPI:
    """uvicorn --factory leakguard.api.app:app_from_env"""
    return create_app()
