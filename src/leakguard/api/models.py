"""Pydantic models for the API."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Ticket(BaseModel):
    ticket_id: str
    finding_id: str
    status: str
    priority: str
    owner_team: str
    title: str
    root_cause: str
    steps: list
    estimated_loss_usd: float
    estimated_recovery_usd: float
    recovery_basis: Optional[str] = None
    evidence_refs: dict = {}
    provider: Optional[str] = None
    model: Optional[str] = None
    created_ts: Optional[str] = None
    decided_by: Optional[str] = None
    decided_ts: Optional[str] = None
    decision_note: Optional[str] = None


class FindingSummary(BaseModel):
    id: str
    leak_type: str
    estimated_loss_usd: float
    confidence: float
    n_affected: int
    priority: str
    status: str = Field(description="ticket status (draft/approved/rejected/sent) or no_ticket")
    ticket_id: Optional[str] = None
    title: Optional[str] = None


class FindingPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[FindingSummary]


class Evidence(BaseModel):
    summary: dict
    queries: list[str]
    sample_rows: list
    source_table: str
    source_rows: list
    bank_rows: list = []


class FindingDetail(BaseModel):
    finding: FindingSummary
    affected_ids_sample: list[str]
    evidence: Evidence
    ticket: Optional[Ticket] = None


class ApproveRequest(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=120)
    approver: str = Field(min_length=1, max_length=80, description="name of the human reviewer")
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


class ApproveResponse(BaseModel):
    ticket: Ticket
    audit_entries: int
    audit_chain_ok: bool


class Metrics(BaseModel):
    synthetic_notice: str
    findings_total: int
    money_at_risk_usd: float
    money_at_risk_by_leak_type: dict[str, float]
    findings_by_leak_type: dict[str, int]
    findings_by_priority: dict[str, int]
    tickets_by_status: dict[str, int]
    recovered_to_date_usd: float = Field(description="estimated recovery of approved and sent tickets")
    pending_recovery_usd: float = Field(description="estimated recovery of tickets still in draft")
    eval_summary: Optional[dict] = None
