"""Phase 5: API tests on the small SYNTHETIC dataset (in-process ASGI client, no network)."""
import json

import duckdb
import pytest

from asgi_client import Client
from leakguard.agent import Investigator
from leakguard.agent.__main__ import open_state
from leakguard.api import create_app
from leakguard.audit import AuditLog
from leakguard.config import ROOT, load_config
from leakguard.datagen import generate
from leakguard.datagen.io import write_all
from leakguard.detectors import detect_all
from leakguard.detectors.__main__ import save_findings
from leakguard.llm import get_provider
from leakguard.mcp.tools import ReadOnlyTools
from leakguard.recon import run_recon

KEY = "test-key-not-a-secret"
H = {"X-API-Key": KEY}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    out = tmp_path_factory.mktemp("api")
    cfg = load_config(ROOT / "config" / "small.toml")
    write_all(generate(cfg), out, cfg)
    con = duckdb.connect(str(out / "leakguard.duckdb"))
    run_recon(con)
    save_findings(con, detect_all(con), out)
    con.close()
    state = out / "state"
    audit, store = open_state(state)
    tools = ReadOnlyTools(out / "leakguard.duckdb")
    inv = Investigator(tools, get_provider("mock"), audit, store, "RUNAPI")
    for fid in inv.finding_ids():
        inv.process(fid)
    audit.con.close()
    tools.con.close()
    results = out / "results.json"
    results.write_text(json.dumps({"holdout": {"leakguard": {"misrating": {"precision": 1.0, "recall": 0.9, "fpr": 0.0, "caught_loss_pct": 0.9, "true_loss_usd": 10.0}},
                                               "baseline": {"misrating": {"precision": 0.1, "recall": 0.5, "fpr": 0.03, "caught_loss_pct": 0.5, "true_loss_usd": 10.0}}}}))
    return {"db": out / "leakguard.duckdb", "state": state, "results": results}


@pytest.fixture()
def client(env):
    app = create_app(env["db"], env["state"], env["results"], api_key=KEY)
    return Client(app), app


def draft_ticket(c):
    page = c.get("/findings?status=draft&limit=1").json()
    return page["items"][0]


def test_health(client):
    c, _ = client
    r = c.get("/health").json()
    assert r["status"] == "ok" and r["findings"] > 0 and "SYNTHETIC" in r["notice"]


def test_docs_and_openapi(client):
    c, _ = client
    assert c.get("/docs").status_code == 200
    paths = c.get("/openapi.json").json()["paths"]
    assert {"/health", "/findings", "/findings/{finding_id}", "/approve", "/metrics"} <= set(paths)


def test_findings_filter_sort_paginate(client):
    c, _ = client
    page = c.get("/findings?limit=5").json()
    assert page["total"] > 5 and len(page["items"]) == 5
    losses = [i["estimated_loss_usd"] for i in page["items"]]
    assert losses == sorted(losses, reverse=True)
    nxt = c.get("/findings?limit=5&offset=5").json()["items"]
    assert not {i["id"] for i in nxt} & {i["id"] for i in page["items"]}
    asc = c.get("/findings?sort=loss_asc&limit=3").json()["items"]
    assert [i["estimated_loss_usd"] for i in asc] == sorted(i["estimated_loss_usd"] for i in asc)
    lt = page["items"][0]["leak_type"]
    only = c.get(f"/findings?leak_type={lt}&limit=200").json()
    assert only["total"] > 0 and {i["leak_type"] for i in only["items"]} == {lt}
    p = page["items"][0]["priority"]
    assert {i["priority"] for i in c.get(f"/findings?priority={p}&limit=200").json()["items"]} == {p}
    assert c.get("/findings?status=approved").json()["total"] == 0


def test_findings_validation(client):
    c, _ = client
    assert c.get("/findings?limit=0").status_code == 422
    assert c.get("/findings?limit=100000").status_code == 422
    assert c.get("/findings?sort=random").status_code == 422
    assert c.get("/findings?priority=P9").status_code == 422


def test_finding_detail_has_evidence_and_ticket(client):
    c, _ = client
    f = draft_ticket(c)
    d = c.get(f"/findings/{f['id']}").json()
    assert d["finding"]["id"] == f["id"] and d["evidence"]["queries"] and d["evidence"]["source_rows"]
    assert d["ticket"]["ticket_id"] == f["ticket_id"] and len(d["ticket"]["steps"]) >= 3 and d["ticket"]["root_cause"]


def test_unknown_finding_is_404(client):
    c, _ = client
    assert c.get("/findings/F-NOPE-9999").status_code == 404
    assert c.get("/findings/bad id!").status_code == 404


def test_metrics(client):
    c, _ = client
    m = c.get("/metrics").json()
    assert m["findings_total"] == sum(m["findings_by_leak_type"].values()) == sum(m["findings_by_priority"].values())
    assert m["money_at_risk_usd"] == pytest.approx(sum(m["money_at_risk_by_leak_type"].values()), abs=0.05)
    assert m["tickets_by_status"].get("draft", 0) > 0 and m["recovered_to_date_usd"] == 0
    assert m["eval_summary"]["holdout"]["leakguard"]["by_leak_type"]["misrating"]["recall"] == 0.9
    assert "SYNTHETIC" in m["synthetic_notice"]


def test_approve_requires_api_key(client):
    c, _ = client
    body = {"ticket_id": draft_ticket(c)["ticket_id"], "approver": "Keith", "decision": "approve"}
    assert c.post("/approve", json=body).status_code == 401
    assert c.post("/approve", json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    assert draft_ticket(c)["status"] == "draft"


def test_approve_disabled_without_server_key(env, monkeypatch):
    monkeypatch.delenv("LEAKGUARD_API_KEY", raising=False)
    c = Client(create_app(env["db"], env["state"], env["results"]))
    assert c.post("/approve", json={"ticket_id": "x", "approver": "K", "decision": "approve"}, headers=H).status_code == 503


def test_approve_audited_chain_verifies_and_no_double_decision(client, env):
    c, app = client
    f = draft_ticket(c)
    before = c.get("/metrics").json()
    body = {"ticket_id": f["ticket_id"], "approver": "Keith Nkiwane", "decision": "approve", "note": "looks right"}
    r = c.post("/approve", json=body, headers=H)
    assert r.status_code == 200
    out = r.json()
    assert out["ticket"]["status"] == "approved" and out["ticket"]["decided_by"] == "Keith Nkiwane" and out["audit_chain_ok"]
    assert c.post("/approve", json=body, headers=H).status_code == 409                      # cannot approve twice
    assert c.post("/approve", json={**body, "decision": "reject"}, headers=H).status_code == 409   # nor flip it
    after = c.get("/metrics").json()
    assert after["recovered_to_date_usd"] == pytest.approx(before["recovered_to_date_usd"] + out["ticket"]["estimated_recovery_usd"], abs=0.01)
    assert c.get(f"/findings?status=approved&limit=5").json()["total"] == 1
    # the decision is in the audit log under the human's name, and the chain still verifies from a fresh reader
    ok, msg = AuditLog(env["state"]).verify()
    assert ok, msg
    lines = [json.loads(x) for x in (env["state"] / "audit.jsonl").read_text().splitlines()]
    last = [e for e in lines if e["event"] == "ticket_approved"][-1]
    assert last["actor"] == "Keith Nkiwane" and f["ticket_id"] in last["input_json"]


def test_reject_and_validation_and_unknown_ticket(client):
    c, _ = client
    f = c.get("/findings?status=draft&limit=1&offset=1").json()["items"][0]
    base = {"ticket_id": f["ticket_id"], "approver": "Keith", "decision": "reject", "note": "not a real leak"}
    assert c.post("/approve", json={**base, "approver": "agent"}, headers=H).status_code == 422       # machines cannot decide
    assert c.post("/approve", json={**base, "decision": "maybe"}, headers=H).status_code == 422
    assert c.post("/approve", json={**base, "approver": ""}, headers=H).status_code == 422
    assert c.post("/approve", json={**base, "ticket_id": "TKT-NOPE"}, headers=H).status_code == 404
    r = c.post("/approve", json=base, headers=H)
    assert r.status_code == 200 and r.json()["ticket"]["status"] == "rejected" and r.json()["audit_chain_ok"]
    assert c.get("/metrics").json()["tickets_by_status"]["rejected"] >= 1


def test_findings_db_stays_read_only(env):
    app = create_app(env["db"], env["state"], env["results"], api_key=KEY)
    tools = ReadOnlyTools(env["db"])
    with pytest.raises(duckdb.Error):
        tools.con.execute("UPDATE findings SET estimated_loss_usd = 0")


def test_dashboard_client_reports_unreachable_api_and_hides_key():
    from leakguard.dashboard.client import ApiClient, ApiError
    c = ApiClient("http://127.0.0.1:9", api_key="k")
    with pytest.raises(ApiError) as e:
        c.metrics()
    assert e.value.status == 0 and "cannot reach" in str(e.value) and "k" != str(e.value)
    assert ApiClient("http://x", api_key="").can_write is False
