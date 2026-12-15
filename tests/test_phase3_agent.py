"""Phase 3: read-only tools, MCP stdio server, audit chain, approval gate, mock LLM, priority. SYNTHETIC data."""
import json
import os
import subprocess
import sys

import duckdb
import pytest

from leakguard.agent import Investigator, TicketStore, priority
from leakguard.agent.__main__ import main as agent_cli
from leakguard.agent.__main__ import open_state
from leakguard.audit import AuditLog
from leakguard.config import ROOT, load_config
from leakguard.datagen import generate
from leakguard.datagen.io import write_all
from leakguard.detectors import detect_all
from leakguard.detectors.__main__ import save_findings
from leakguard.llm import get_provider
from leakguard.llm import base as llm_base
from leakguard.mcp.tools import ReadOnlyTools, ToolError
from leakguard.recon import run_recon


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    out = tmp_path_factory.mktemp("lg")
    cfg = load_config(ROOT / "config" / "small.toml")
    write_all(generate(cfg), out, cfg)
    con = duckdb.connect(str(out / "leakguard.duckdb"))
    run_recon(con)
    save_findings(con, detect_all(con), out)
    con.close()
    return out / "leakguard.duckdb"


@pytest.fixture(scope="module")
def tools(db_path):
    return ReadOnlyTools(db_path)


def first_finding(tools, leak_type=None):
    sql = "SELECT id FROM findings" + (" WHERE leak_type = ?" if leak_type else "") + " ORDER BY id LIMIT 1"
    return tools.con.execute(sql, [leak_type] if leak_type else []).fetchall()[0][0]


# ------------------------------------------------------------------ tools
def test_tools_are_read_only(tools):
    for sql in ("DELETE FROM billing_records", "UPDATE billing_records SET amount = 0", "CREATE TABLE x (a INT)",
                "INSERT INTO findings SELECT * FROM findings"):
        with pytest.raises(duckdb.Error):
            tools.con.execute(sql)


def test_tools_validate_input_and_cap_rows(tools):
    with pytest.raises(ToolError):
        tools.call("run_sql", {"sql": "SELECT 1"})                                  # no such tool
    with pytest.raises(ToolError):
        tools.call("get_subscriber_summary", {"sub_id": "S1' OR '1'='1"})           # rejected, never reaches SQL
    with pytest.raises(ToolError):
        tools.call("get_finding", {"finding_id": "F-X", "extra": 1})               # unexpected argument
    fid = first_finding(tools, "interconnect_bypass")
    out = tools.call("get_evidence_rows", {"finding_id": fid, "limit": 10_000})
    assert 0 < len(out["rows"]) <= 50
    assert "msisdn" not in json.dumps(out) and "b_number" not in json.dumps(out)    # least privilege: no phone numbers
    sub = tools.call("get_subscriber_summary", {"sub_id": "S000001"})
    assert "msisdn" not in sub["subscriber"] and "wallet_id" not in sub["subscriber"]


def test_float_evidence_includes_bank_side(tools):
    out = tools.call("get_evidence_rows", {"finding_id": first_finding(tools, "float_mismatch")})
    assert out["table"] == "agent_float_ledger" and "bank_rows" in out


# ------------------------------------------------------------------ MCP stdio round trip
def test_mcp_stdio_round_trip(db_path, tools):
    fid = first_finding(tools)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_finding", "arguments": {"finding_id": fid}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "drop_table", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "nope"}]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    p = subprocess.run([sys.executable, "-m", "leakguard.mcp", "--db", str(db_path)], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, env=env, timeout=60)
    resp = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
    assert set(resp) == {1, 2, 3, 4, 5}                                         # the notification got no reply
    assert resp[1]["result"]["serverInfo"]["name"] == "leakguard-readonly" and "tools" in resp[1]["result"]["capabilities"]
    names = {t["name"] for t in resp[2]["result"]["tools"]}
    assert {"get_finding", "get_evidence_rows", "get_subscriber_summary", "get_rate_plan", "get_recon_day"} <= names
    assert json.loads(resp[3]["result"]["content"][0]["text"])["id"] == fid and not resp[3]["result"]["isError"]
    assert resp[4]["result"]["isError"]
    assert resp[5]["error"]["code"] == -32601


# ------------------------------------------------------------------ audit log
def test_audit_chain_verifies_and_detects_tampering(tmp_path):
    log = AuditLog(tmp_path)
    for i in range(5):
        log.append(run_id="R", event="tool_call", tool="get_finding", input={"i": i}, output={"x": i})
    assert log.verify()[0]
    assert not any(hasattr(AuditLog, m) for m in ("update", "delete", "remove", "clear"))     # append-only API
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    e = json.loads(lines[2]); e["output_preview"] = "{\"x\":999}"; lines[2] = json.dumps(e)
    (tmp_path / "audit.jsonl").write_text("\n".join(lines) + "\n")
    ok, msg = log.verify()
    assert not ok and "3" in msg


def test_audit_detects_table_edit_and_deletion(tmp_path):
    log = AuditLog(tmp_path)
    for i in range(4):
        log.append(run_id="R", event="e", input={"i": i}, output=i)
    log.con.execute("UPDATE audit_log SET actor = 'mallory' WHERE seq = 2")
    assert not log.verify()[0]
    log2 = AuditLog(tmp_path / "b")
    for i in range(4):
        log2.append(run_id="R", event="e", output=i)
    log2.con.execute("DELETE FROM audit_log WHERE seq = 3")
    assert not log2.verify()[0]


# ------------------------------------------------------------------ approval gate
@pytest.fixture()
def run(tmp_path, db_path):
    audit, store = open_state(tmp_path / "state")
    inv = Investigator(ReadOnlyTools(db_path), get_provider("mock"), audit, store, "RUNTEST")
    tickets = [inv.process(f) for f in inv.finding_ids(top=6)]
    return audit, store, tickets, tmp_path / "state"


def test_agent_drafts_tickets_and_audits_every_step(run):
    audit, store, tickets, _ = run
    assert len(tickets) == 6 and all(t["status"] == "draft" for t in tickets)
    t = tickets[0]
    assert t["root_cause"] and json.loads(t["steps_json"]) and t["owner_team"] and t["provider"] == "mock"
    events = [e["event"] for e in audit.entries()]
    assert events.count("llm_call") == 6 and events.count("ticket_drafted") == 6 and events.count("tool_call") >= 12
    assert all(e["run_id"] == "RUNTEST" and e["finding_id"] for e in audit.entries())
    assert audit.verify()[0]


def test_ticket_cannot_be_sent_without_human_approval(run):
    audit, store, tickets, state = run
    tid = tickets[0]["ticket_id"]
    with pytest.raises(PermissionError):
        store.send(tid, "keith")                                                 # still a draft
    with pytest.raises(PermissionError):
        store.approve(tid, "agent")                                              # machines cannot approve
    assert not (state / "outbox.jsonl").exists()
    store.approve(tid, "keith", "checked evidence")
    assert store.send(tid, "keith")["status"] == "sent"
    assert json.loads((state / "outbox.jsonl").read_text().splitlines()[0])["ticket_id"] == tid
    rej = tickets[1]["ticket_id"]
    store.reject(rej, "keith", "duplicate")
    with pytest.raises(PermissionError):
        store.send(rej, "keith")
    ev = [e["event"] for e in audit.entries()]
    assert {"ticket_approved", "ticket_sent", "ticket_rejected", "ticket_send_refused"} <= set(ev)
    assert audit.verify()[0]


def test_cli_approve_and_send(run):
    _, _, tickets, state = run
    tid = tickets[2]["ticket_id"]
    assert agent_cli(["--state", str(state), "send", tid, "--by", "keith"]) == 2              # refused
    assert agent_cli(["--state", str(state), "approve", tid, "--by", "keith"]) == 0
    assert agent_cli(["--state", str(state), "send", tid, "--by", "keith"]) == 0
    assert agent_cli(["--state", str(state), "verify-audit"]) == 0


# ------------------------------------------------------------------ LLM layer and priority
def test_mock_provider_is_deterministic(run, tools):
    inv = Investigator(tools, get_provider("mock"), None, None, "X")
    inv.tool = lambda fid, name, args: tools.call(name, args)                     # no audit needed here
    ctx = inv.gather(first_finding(tools, "misrating"))
    prompt = "CONTEXT_JSON:\n" + json.dumps(ctx, sort_keys=True, default=str)
    a, b = get_provider("mock").complete("s", prompt), get_provider("mock").complete("s", prompt)
    assert a.text == b.text and json.loads(a.text)["root_cause"]


def test_real_providers_need_env_keys_and_build_requests(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(llm_base.LLMError):
        get_provider("openai").complete("s", "u")
    seen = {}

    def fake_post(url, headers, payload, timeout=60):
        seen.update(url=url, headers=headers, payload=payload)
        if "anthropic" in url:
            return {"content": [{"type": "text", "text": "{}"}]}
        return {"choices": [{"message": {"content": "{}"}}]}
    monkeypatch.setattr(llm_base, "_post", fake_post)
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    r = get_provider("xai").complete("s", "u")
    assert seen["url"].startswith("https://api.x.ai/") and seen["headers"]["Authorization"] == "Bearer test-key" and r.provider == "xai"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k2")
    get_provider("anthropic", "claude-x").complete("sys", "u")
    assert seen["headers"]["x-api-key"] == "k2" and seen["payload"]["system"] == "sys" and seen["payload"]["model"] == "claude-x"
    with pytest.raises(llm_base.LLMError):
        get_provider("nope")


def test_priority_is_deterministic_by_money():
    assert [priority(x) for x in (500, 100, 99.99, 25, 5, 4.99, 0)] == ["P1", "P1", "P2", "P2", "P3", "P4", "P4"]


def test_findings_processed_in_loss_order(tools):
    inv = Investigator(tools, None, None, None, "X")
    ids = inv.finding_ids()
    losses = dict(tools.con.execute("SELECT id, estimated_loss_usd FROM findings").fetchall())
    assert [losses[i] for i in ids] == sorted(losses.values(), reverse=True)


def test_bad_llm_output_falls_back_to_template(tmp_path, db_path):
    class Junk:
        def complete(self, s, u):
            return llm_base.LLMResult("I think this is fine, not a leak!", "junk", "junk-1")
    audit, store = open_state(tmp_path / "s")
    inv = Investigator(ReadOnlyTools(db_path), Junk(), audit, store, "R")
    t = inv.process(inv.finding_ids(1)[0])
    assert t["status"] == "draft" and t["root_cause"]                              # the finding still stands
    assert "llm_output_rejected" in [e["event"] for e in audit.entries()]
