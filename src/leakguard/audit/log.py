"""Append-only audit log, stored twice: a DuckDB table and a JSONL file in the agent state folder.

There is deliberately no update or delete method. Each entry stores the previous entry's hash and its own hash
(SHA-256 over the canonical JSON of its fields), so editing, deleting or reordering any entry breaks verify()."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

GENESIS = "0" * 64
PREVIEW_CHARS = 400
COLUMNS = ["seq", "ts", "run_id", "finding_id", "actor", "event", "tool", "input_json", "output_sha256", "output_preview",
           "provider", "model", "prev_hash", "entry_hash"]


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _hash(entry: dict) -> str:
    return hashlib.sha256(_canon({k: entry[k] for k in COLUMNS if k != "entry_hash"}).encode()).hexdigest()


def state_connection(state_dir) -> duckdb.DuckDBPyConnection:
    d = Path(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(d / "agent.duckdb"))


class AuditLog:
    def __init__(self, state_dir, con=None):
        self.dir = Path(state_dir)
        self.con = con or state_connection(state_dir)
        self.jsonl = self.dir / "audit.jsonl"
        self.con.execute("CREATE TABLE IF NOT EXISTS audit_log (seq BIGINT PRIMARY KEY, ts VARCHAR, run_id VARCHAR, finding_id VARCHAR, "
                         "actor VARCHAR, event VARCHAR, tool VARCHAR, input_json VARCHAR, output_sha256 VARCHAR, output_preview VARCHAR, "
                         "provider VARCHAR, model VARCHAR, prev_hash VARCHAR, entry_hash VARCHAR)")

    def append(self, *, run_id, event, actor="agent", finding_id=None, tool=None, input=None, output=None, provider=None, model=None) -> dict:
        last = self.con.execute("SELECT seq, entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchall()
        seq, prev = (last[0][0] + 1, last[0][1]) if last else (1, GENESIS)
        out_text = output if isinstance(output, str) else _canon(output)
        entry = {"seq": seq, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "run_id": run_id,
                 "finding_id": finding_id, "actor": actor, "event": event, "tool": tool,
                 "input_json": None if input is None else _canon(input),
                 "output_sha256": hashlib.sha256(out_text.encode()).hexdigest(), "output_preview": out_text[:PREVIEW_CHARS],
                 "provider": provider, "model": model, "prev_hash": prev}
        entry["entry_hash"] = _hash(entry)
        self.con.execute(f"INSERT INTO audit_log VALUES ({','.join('?' * len(COLUMNS))})", [entry[c] for c in COLUMNS])
        with open(self.jsonl, "a") as f:
            f.write(_canon(entry) + "\n")
        return entry

    def entries(self) -> list:
        rows = self.con.execute(f"SELECT {', '.join(COLUMNS)} FROM audit_log ORDER BY seq").fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]

    def verify(self) -> tuple:
        """(True, 'ok: N entries') or (False, reason). Checks the chain in the table and that the JSONL copy matches it."""
        db = self.entries()
        prev = GENESIS
        for i, e in enumerate(db, 1):
            if e["seq"] != i:
                return False, f"sequence gap at {i}"
            if e["prev_hash"] != prev:
                return False, f"broken chain at seq {i}"
            if _hash(e) != e["entry_hash"]:
                return False, f"entry {i} was modified"
            prev = e["entry_hash"]
        lines = self.jsonl.read_text().splitlines() if self.jsonl.exists() else []
        if len(lines) != len(db):
            return False, f"JSONL has {len(lines)} entries, table has {len(db)}"
        for e, line in zip(db, lines):
            j = json.loads(line)
            if j != e or _hash(j) != j["entry_hash"]:
                return False, f"JSONL entry {e['seq']} differs from the table or was modified"
        return True, f"ok: {len(db)} entries"
