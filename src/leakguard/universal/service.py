"""Live analysis service used by the HTTP API (stdlib + duckdb only, no pandas).

Uploaded files are written to a private temporary directory for the duration of one request, loaded into an
in-memory DuckDB, and deleted before the response is returned.
File contents are processed in memory and not stored by the application. The hosting platform keeps standard request logs."""
import csv
import io
import shutil
import tempfile
from pathlib import Path

from .core import COLUMN_TYPES, RULE_KINDS, connect_csv, detect, evaluate
from .packs import PACKS

ALIASES = {"airport": "airports", "bank": "banking", "telco": "telecom"}
REQUIRED = ["agreements", "events", "charges"]          # settlements is optional (only the 'uncollected' rule needs it)
MAX_BYTES = 4_400_000                                     # Vercel request bodies are capped at 4.5 MB
SAMPLE_DIR = Path(__file__).resolve().parent / "samples"
COLUMN_DOCS = {
    "agreement_id": "Unique id of the agreement / tariff line", "counterparty": "Customer, account, airline, tenant or project id",
    "item": "Billable item code (must match the pack's items)", "basis": "per_unit | pct_of_value | cost_plus",
    "rate": "per_unit: price per unit; pct_of_value: fraction of value (0.015 = 1.5%); cost_plus: markup fraction",
    "event_id": "Unique id of the event (usage, movement, timesheet, fee trigger...)", "ts": "Date, YYYY-MM-DD",
    "qty": "Units (minutes, tonnes, hours, pax...)", "value": "Money value of the event in USD (balance, notional, cost, sales)",
    "source": "system (normal events) | reported / measured (for revenue-share items)",
    "charge_id": "Unique id of the invoice / posting line", "due_ts": "Payment due date, YYYY-MM-DD",
    "amount": "Amount in USD", "status": "billed | waived", "approved_by": "Name of the approver for a waiver (blank if none)",
    "settlement_id": "Unique id of the payment",
}


class AnalyzeError(Exception):
    def __init__(self, status, message, details=None):
        super().__init__(message)
        self.status, self.message, self.details = status, message, details or {}


def get_pack(name):
    key = ALIASES.get((name or "").strip().lower(), (name or "").strip().lower())
    if key not in PACKS:
        raise AnalyzeError(404, f"unknown pack '{name}'", {"packs": sorted(PACKS)})
    return key, PACKS[key]


def pack_items(mod):
    return sorted({i for r in mod.RULES for i in r.items})


def packs_list(base=""):
    return {"synthetic_samples": True, "packs": [{
        "pack": k, "title": m.TITLE, "summary": m.SUMMARY, "rules": len(m.RULES), "items": pack_items(m),
        "schema": f"{base}/api/schema/{k}", "run_sample": f"{base}/api/analyze?pack={k}&sample=1",
        "page": f"{base}/packs/{k}", "templates": {t: f"{base}/templates/{k}/{t}.csv" for t in COLUMN_TYPES},
    } for k, m in PACKS.items()]}


def schema(name, base=""):
    key, mod = get_pack(name)
    return {
        "pack": key, "title": mod.TITLE, "summary": mod.SUMMARY, "currency": "USD", "date_format": "YYYY-MM-DD",
        "required_tables": REQUIRED, "optional_tables": ["settlements"], "max_upload_bytes": MAX_BYTES,
        "items": pack_items(mod), "bases": ["per_unit", "pct_of_value", "cost_plus"],
        "tables": {t: {"meaning": mod.MAPPING[t], "columns": [{"name": c, "type": ty, "doc": COLUMN_DOCS[c]} for c, ty in cols.items()],
                       "template": f"{base}/templates/{key}/{t}.csv", "sample": f"{base}/data/packs/{key}/{t}.csv"}
                   for t, cols in COLUMN_TYPES.items()},
        "rules": [r.describe() for r in mod.RULES], "rule_kinds": {k: v[1] for k, v in RULE_KINDS.items()},
        "join_keys": "events -> agreements on (counterparty, item); charges -> events on event_id; settlements -> charges on charge_id",
    }


def _check_header(table, data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AnalyzeError(400, f"{table}.csv is not UTF-8 text")
    header = next(csv.reader(io.StringIO(text)), [])
    header = [h.strip().lower() for h in header]
    missing = [c for c in COLUMN_TYPES[table] if c not in header]
    if missing:
        raise AnalyzeError(400, f"{table}.csv is missing columns: {', '.join(missing)}",
                           {"expected": list(COLUMN_TYPES[table]), "got": header})
    return text


def analyze(name, files=None, sample=False):
    """files: {table: bytes}. sample=True runs the pack's labeled SYNTHETIC sample and scores it against ground truth."""
    key, mod = get_pack(name)
    tmp = Path(tempfile.mkdtemp(prefix="lg-"))
    try:
        if sample or not files:
            if not sample:
                raise AnalyzeError(400, "send CSV files (agreements, events, charges, optional settlements) or sample=1")
            d = SAMPLE_DIR / key
            paths = {t: d / f"{t}.csv" for t in COLUMN_TYPES}
        else:
            files = {k.lower().removesuffix(".csv"): v for k, v in files.items() if v}
            unknown = sorted(set(files) - set(COLUMN_TYPES))
            if unknown:
                raise AnalyzeError(400, f"unknown table(s): {', '.join(unknown)}", {"tables": list(COLUMN_TYPES)})
            miss = [t for t in REQUIRED if t not in files]
            if miss:
                raise AnalyzeError(400, f"missing required file(s): {', '.join(miss)}", {"required": REQUIRED})
            if sum(len(v) for v in files.values()) > MAX_BYTES:
                raise AnalyzeError(413, f"upload too large (max {MAX_BYTES} bytes in total)")
            paths = {}
            for t, data in files.items():
                text = _check_header(t, data)
                paths[t] = tmp / f"{t}.csv"
                paths[t].write_text(text)
        try:
            con = connect_csv(paths)
        except AnalyzeError:
            raise
        except Exception as exc:  # bad dates / numbers
            raise AnalyzeError(400, "could not load the CSVs: " + str(exc).splitlines()[0][:300])
        rows = {t: con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0] for t in COLUMN_TYPES}
        q = lambda sql: con.execute(sql).fetchall()[0][0]  # noqa: E731
        items = pack_items(mod)
        quoted = ", ".join("'" + i + "'" for i in items)
        warnings = []
        n = q("SELECT count(*) FROM events e WHERE NOT EXISTS (SELECT 1 FROM agreements a WHERE a.counterparty = e.counterparty AND a.item = e.item)")
        if n:
            warnings.append(f"{n} events have no matching agreement (counterparty, item) and are ignored by price-based rules")
        n = q(f"SELECT count(*) FROM events WHERE item NOT IN ({quoted})")
        if n:
            warnings.append(f"{n} events use items this pack has no rule for (expected items: {', '.join(items)})")
        n = q("SELECT count(*) FROM charges c WHERE NOT EXISTS (SELECT 1 FROM events e WHERE e.event_id = c.event_id)")
        if n:
            warnings.append(f"{n} charges reference an event_id that is not in events")
        if rows["settlements"] == 0:
            warnings.append("no settlements: the 'uncollected' rule will treat every past-due charge as unpaid")
        findings = detect(con, mod.RULES, key)
        out = {"pack": key, "title": mod.TITLE, "mode": "sample" if sample else "upload", "synthetic": bool(sample),
               "stored": False, "deterministic": True, "rows": rows, "warnings": warnings,
               "total_findings": len(findings), "total_estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in findings), 2),
               "by_rule": [{"rule_id": r.id, "name": r.name, "kind": r.kind,
                            "findings": sum(1 for f in findings if f["rule_id"] == r.id),
                            "records": sum(f["n_affected"] for f in findings if f["rule_id"] == r.id),
                            "estimated_loss_usd": round(sum(f["estimated_loss_usd"] for f in findings if f["rule_id"] == r.id), 2)}
                           for r in mod.RULES],
               "findings": sorted(findings, key=lambda f: -f["estimated_loss_usd"])}
        if sample:
            out["notice"] = "SYNTHETIC sample data generated by LeakGuard with labeled ground truth."
            with open(SAMPLE_DIR / key / "ground_truth.csv", newline="") as fh:
                gt = list(csv.DictReader(fh))
            out["evaluation"] = {k: {m: (round(v, 4) if isinstance(v, float) else v) for m, v in s.items()}
                                 for k, s in evaluate(con, mod.RULES, findings, gt).items()}
        con.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
